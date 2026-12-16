"""Compare fixed CLI tasks with scripted Python workflows and an offline operation search control."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from importlib import metadata
from pathlib import Path

import cad_for_ai
from cad_for_ai.core.registry import Registry
from cad_for_ai.core.render import estimate_tokens

if __package__:
    from . import bench
else:
    import bench

# Public task titles are the queries. Multi-step tasks need one designated operation to score.
KEY_STEPS = {"02_hinge_motion": "sweep", "04_cut_area": "offset", "07_scan": "error", "09_step": "inspect"}
SCRIPT = Path(__file__).resolve()


def compact(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def version(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def scripted(steps: list[dict]) -> list[dict]:
    """Run inside a fresh Python process. It receives no expected values."""
    state = {}
    outputs = []
    for step in steps:
        params = bench.resolve(step["params"], state)
        answer = json.loads(str(cad_for_ai.call(step["op"], fields=step["fields"], **params)))
        if not answer["ok"]:
            raise ValueError(f"{step['op']}: {answer['error']['code']}")
        state[step["id"]] = answer
        # Return every requested field, including intermediate model refs, poses and verdicts.
        outputs.append({k: v for k, v in answer.items() if k not in ("ok", "id", "op", "meta", "summary")})
    return outputs


def python_task(task: dict, workspace: Path, env: dict) -> dict:
    workspace.mkdir()
    for name in task.get("files", []):
        shutil.copyfile(bench.ROOT / "tests/data/slicers" / name, workspace / name)
    steps = [{key: step[key] for key in ("id", "op", "params", "fields")} for step in task["steps"]]
    run = subprocess.run(
        [sys.executable, str(SCRIPT), "--python-task"],
        input=compact(steps),
        encoding="utf-8",
        capture_output=True,
        cwd=workspace,
        env={**env, "CADFORAI_WORKSPACE": str(workspace)},
        timeout=600 * len(steps),
        check=False,
    )
    raw = run.stdout.rstrip("\r\n")
    report = {"ok": False, "round_trips": 1, "output_tokens": estimate_tokens(raw), "calls": []}
    if run.returncode:
        report["error"] = f"Python workflow exited {run.returncode}"
        print(run.stderr, file=sys.stderr)
        return report
    for step, answer in zip(task["steps"], json.loads(raw), strict=True):
        values = {key: bench.field(answer, key) for key in step["expect"]}
        passed = bool(values) and all(bench.matches(values[k], v) for k, v in step["expect"].items())
        report["calls"].append({"op": step["op"], "passed": passed, "values": values})
    report["ok"] = bool(steps) and all(c["passed"] for c in report["calls"])
    return report


def words(text: str) -> set[str]:
    return set(re.findall("[a-z0-9]+", text.lower())) - {"a", "an", "the", "of", "for", "and", "in", "at", "to"}


def discovery(task: dict, registry: Registry, catalog: dict) -> dict:
    """Only the query is available to either ranking. Score one key operation per workflow."""
    key = KEY_STEPS.get(task["id"], task["steps"][0]["id"])
    target = next(step["op"] for step in task["steps"] if step["id"] == key)
    workflow = list(dict.fromkeys(step["op"] for step in task["steps"]))
    return rank_workflow(task["title"], registry, catalog, workflow, target)


def rank_workflow(query: str, registry: Registry, catalog: dict, workflow: list[str], target: str) -> dict:
    """Run two searches on the same plain text. Targets only enter the scoring record."""
    terms = words(query)
    scores = {e.name: len(terms & words(" ".join([e.name, e.summary, *e.keywords]))) for e in catalog.values()}
    lexical = sorted((name for name, score in scores.items() if score), key=lambda name: (-scores[name], name))[:3]
    ranked = [e.name for e in registry.find(query, limit=3)]
    return {"query": query, "target": target, "workflow": workflow, "registry": ranked, "word_overlap": lexical}


def retrieval(tasks: list[dict], method: str) -> dict:
    """Report partial workflow coverage too. A top-three list may be shorter than the workflow."""
    searches = [task["search"] for task in tasks]
    covered = [len(set(s[method]).intersection(s["workflow"])) for s in searches]
    return {
        "target_hits": sum(s["target"] in s[method] for s in searches),
        "tasks_with_any_step": sum(count > 0 for count in covered),
        "steps_hit": sum(covered),
        "steps_possible": sum(len(s["workflow"]) for s in searches),
    }


def inputs(task: dict) -> str:
    files = {}
    for name in task.get("files", []):
        if name not in ("orca242_comb.gcode", "orca242_comb_dropout.gcode"):
            raise ValueError(f"unrecognized fixture {name}")
        files[name] = hashlib.sha256((bench.ROOT / "tests/data/slicers" / name).read_bytes()).hexdigest()
    return digest({"task": task, "files": files})


def compare(names: list[str], discovery_only: bool) -> dict:
    paths = {p.stem: p for p in sorted(bench.TASKS.glob("*.json"))}
    if not paths or set(names) - paths.keys():
        raise ValueError("choose a task from " + ", ".join(paths))
    tasks = []
    with tempfile.TemporaryDirectory(prefix="cad-compare-") as directory:
        root = Path(directory)
        registry = Registry(plugins=False, cache_dir=root / "index")
        catalog = {e.name: e for e in registry.find(limit=10000)}
        lanes = {"cli": bench.run_task, "python": python_task}
        profiles = {lane: root / lane for lane in lanes}
        for folder in profiles.values():
            folder.mkdir()
        for name, path in paths.items():
            if names and name not in names:
                continue
            task = json.loads(path.read_text(encoding="utf-8"))
            if task["id"] != name or not task["steps"]:
                raise ValueError(f"invalid workflow {name}")
            entry = {"id": name, "inputs_sha256": inputs(task), "search": discovery(task, registry, catalog)}
            tasks.append(entry)
            if discovery_only:
                continue
            # Alternate process order. Neither lane can read the other's CAD workspace or cache.
            for lane in lanes if len(tasks) % 2 else reversed(lanes):
                profile = profiles[lane]
                start = time.perf_counter_ns()
                try:
                    result = lanes[lane](task, profile / name, bench.environment(profile))
                except (ValueError, KeyError, TypeError, IndexError, OSError, subprocess.TimeoutExpired) as exc:
                    result = {"ok": False, "error": str(exc), "calls": [], "round_trips": None, "output_tokens": None}
                result["elapsed_ms"] = round((time.perf_counter_ns() - start) / 1e6, 3)
                entry[lane] = result
            entry["accepted"] = entry["cli"]["ok"] and entry["python"]["ok"]
            print(f"{name} {'pass' if entry['accepted'] else 'failed'}", file=sys.stderr, flush=True)

    report = {
        "format": 1,
        "mode": "offline search" if discovery_only else "scripted CLI and Python",
        "engine": cad_for_ai.__version__,
        "python_version": platform.python_version(),
        "platform": platform.system(),
        "dependencies": {name: version(name) for name in ("numpy", "manifold3d", "build123d", "cadquery-ocp")},
        "runner_sha256": digest([p.read_text(encoding="utf-8") for p in (SCRIPT, Path(bench.__file__))]),
        "catalog_sha256": digest({name: [e.version, e.code_digest, e.available] for name, e in catalog.items()}),
        "search_at_3": {key: retrieval(tasks, key) for key in ("registry", "word_overlap")},
        "tasks": tasks,
        "ok": discovery_only or all(task["accepted"] for task in tasks),
    }
    if not discovery_only:
        report["accepted"] = sum(task["accepted"] for task in tasks)
        for lane in lanes:
            results = [task[lane] for task in tasks]
            report[lane] = {"passed": sum(r["ok"] for r in results)}
            if all(r["ok"] for r in results):
                report[lane]["operations"] = sum(len(r["calls"]) for r in results)
                for metric in ("round_trips", "output_tokens", "elapsed_ms"):
                    report[lane][metric] = round(sum(r[metric] for r in results), 3)
    report["report_sha256"] = digest(report)
    return report


def main() -> int:
    if sys.argv[1:] == ["--python-task"]:
        print(compact(scripted(json.load(sys.stdin))))
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks", nargs="*", help="task IDs, defaults to all twelve")
    parser.add_argument("--discovery-only", action="store_true", help="rank task titles without executing workflows")
    parser.add_argument(
        "--output", type=Path, help="also save a new JSON file, refusing to overwrite an existing report"
    )
    args = parser.parse_args()
    try:
        if args.output and args.output.exists():
            raise ValueError("choose a new report filename")
        report = compare(args.tasks, args.discovery_only)
        rendered = json.dumps(report, indent=2, allow_nan=False)
        if args.output:
            with args.output.open("x", encoding="utf-8") as file:
                file.write(rendered + "\n")
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))
    print(rendered)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

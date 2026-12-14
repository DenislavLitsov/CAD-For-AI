"""Replay fixed CLI workflows, check the answers and count the returned JSON."""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path
from typing import Any

from cad_for_ai.core.render import estimate_tokens

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "bench/tasks"
COMMAND = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")


def field(data: Any, path: str) -> Any:
    """Read a field from a prior response. References are data only."""
    for part in path.split("."):
        data = data[int(part)] if isinstance(data, list) else data[part]
    return data


def resolve(value: Any, state: dict) -> Any:
    if isinstance(value, dict):
        if set(value) == {"from"}:
            return field(state, value["from"])
        return {key: resolve(child, state) for key, child in value.items()}
    if isinstance(value, list):
        return [resolve(child, state) for child in value]
    return value


def matches(actual: Any, expected: Any) -> bool:
    """Numeric expectations are [target, absolute tolerance]. Other expectations are exact."""
    if isinstance(expected, list):
        target, tolerance = expected
        return type(actual) in (float, int) and math.isfinite(actual) and abs(actual - target) <= tolerance
    return type(actual) is type(expected) and actual == expected


def environment(root: Path) -> dict[str, str]:
    """Keep local settings, plugin paths and daemon state out of the replay."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("CADFORAI_")}
    env.update(
        CADFORAI_ALLOW_PLUGINS="false",
        CADFORAI_ALLOW_SCRIPTS="false",
        CADFORAI_DAEMON="off",
        CADFORAI_MAX_WORKERS="2",
        PYTHONUTF8="1",
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
    )
    if os.name == "nt":
        env.update(APPDATA=str(root / "config"), LOCALAPPDATA=str(root / "local"))
    elif sys.platform == "darwin":
        env["HOME"] = str(root)
    else:
        for folder in ("CONFIG", "CACHE", "DATA", "STATE"):
            env[f"XDG_{folder}_HOME"] = str(root / folder.lower())
    return env


def run_task(task: dict, workspace: Path, env: dict) -> dict:
    state: dict[str, dict] = {}
    calls = []
    result = {"id": task["id"], "title": task["title"], "calls": calls, "ok": False}
    workspace.mkdir()
    try:
        for name in task.get("files", []):
            if name not in ("orca242_comb.gcode", "orca242_comb_dropout.gcode"):
                raise ValueError(f"unrecognized fixture {name}")
            shutil.copyfile(ROOT / "tests/data/slicers" / name, workspace / name)
        for step in task["steps"]:
            params = resolve(step["params"], state)
            cmd = [str(COMMAND), step["op"], "--json", "-", "--fields", ",".join(step["fields"])]
            run = subprocess.run(
                cmd,
                input=json.dumps(params),
                cwd=workspace,
                capture_output=True,
                encoding="utf-8",
                env={**env, "CADFORAI_WORKSPACE": str(workspace)},
                timeout=600,
                check=False,
            )
            # Charge the entire answer the client receives, including envelope metadata and warnings.
            raw = run.stdout.rstrip("\r\n")
            record = {
                "op": step["op"],
                "tokens": estimate_tokens(raw),
                "exit": run.returncode,
                "values": {},
                "passed": False,
            }
            calls.append(record)
            answer = json.loads(raw)
            state[step["id"]] = answer
            expected = step["expect"]
            verdict = expected.get("verdict")
            if not answer.get("ok") or run.returncode != int(verdict in ("fail", "incomplete")):
                raise ValueError(
                    f"{step['op']} returned exit {run.returncode}, error {answer.get('error', {}).get('code')}"
                )
            if not expected:
                raise ValueError("step needs an expected answer")
            record["values"] = {key: field(answer, key) for key in expected}
            record["passed"] = all(matches(record["values"][key], val) for key, val in expected.items())
            if not record["passed"]:
                raise ValueError(f"{step['op']} expected {expected}, received {record['values']}")
    except (ValueError, TypeError, KeyError, IndexError, OSError, subprocess.TimeoutExpired) as exc:
        result["error"] = str(exc)
    else:
        result["ok"] = bool(calls)
    result["round_trips"] = len(calls)
    result["output_tokens"] = sum(call["tokens"] for call in calls)
    return result


def benchmark(names: list[str]) -> dict:
    paths = {p.stem: p for p in sorted(TASKS.glob("*.json"))}
    if not paths or set(names) - set(paths):
        raise ValueError("choose a task from " + ", ".join(paths))
    results = []
    with tempfile.TemporaryDirectory(prefix="cad-bench-") as directory:
        root = Path(directory)
        env = environment(root)
        for name, path in paths.items():
            if names and name not in names:
                continue
            task = json.loads(path.read_text(encoding="utf-8"))
            if task["id"] != name:
                raise ValueError(f"task id differs from file stem {name}")
            result = run_task(task, root / name, env)
            results.append(result)
            print(f"{name} {result.get('error', 'pass')}", file=sys.stderr, flush=True)
    return {
        "ok": all(task["ok"] for task in results),
        "tasks": results,
        "passed": sum(task["ok"] for task in results),
        "round_trips": sum(task["round_trips"] for task in results),
        "output_tokens": sum(task["output_tokens"] for task in results),
    }


def check_budget(report: dict, baseline: dict) -> None:
    """Compare like-for-like tasks to a previous run. A 10% increase is allowed."""
    if not baseline.get("ok"):
        raise ValueError("the baseline must be a successful run")
    previous = {task["id"]: task for task in baseline["tasks"]}
    over = []
    for task in report["tasks"]:
        prior = previous.get(task["id"])
        if not prior or [s["op"] for s in prior["calls"]] != [s["op"] for s in task["calls"]]:
            raise ValueError(f"{task['id']} needs a matching baseline workflow")
        if task["output_tokens"] * 10 > prior["output_tokens"] * 11:
            over.append(task["id"])
    report["over_budget"] = over
    report["ok"] = report["ok"] and not over


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks", nargs="*", help="optional task IDs, e.g. 05_sliding_fit 06_stackup")
    parser.add_argument("--baseline", type=Path, help="check for more than 10 percent output growth per task")
    args = parser.parse_args()
    try:
        report = benchmark(args.tasks)
        if args.baseline and report["ok"]:
            check_budget(report, json.loads(args.baseline.read_text(encoding="utf-8-sig")))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

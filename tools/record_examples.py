"""Run public built-in examples in disposable workspaces and verify their published tolerances."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any

from cad_for_ai.core.registry import Registry, plain_json, use_registry

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "src/cad_for_ai/data/validation.json"


def example_key(spec: Any) -> str:
    sample = spec.examples[0]
    content = [spec.name, spec.version, plain_json(sample.params), plain_json(sample.expect)]
    if sample.setup:
        content.append(plain_json(sample.setup))
    if sample.result_from:
        content.append(plain_json(sample.result_from))
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def prepare(name: str, params: dict, workspace: Path) -> str:
    """Supply the local file for the raster tracing example."""
    from cad_for_ai.core.examples import prepare_inputs

    return prepare_inputs(name, params, workspace)


def check_value(name: str, path: str, actual: Any, expected: Any, tol: float) -> None:
    if type(expected) in (int, float):
        valid = type(actual) in (int, float) and math.isclose(actual, expected, rel_tol=0, abs_tol=tol)
    else:
        valid = type(actual) is type(expected) and actual == expected
    if not valid:
        raise ValueError(f"{name} {path}: expected {expected} +/- {tol}, got {actual}")


def verify_record(spec: Any, saved: dict) -> None:
    """Recheck the evidence independently of the input fingerprint and live result."""
    if not saved.get("envelope", {}).get("ok") or saved.get("example_key") != example_key(spec):
        raise ValueError(f"Re-run tools/record_examples.py {spec.name} before building")
    expected = spec.examples[0].expect
    if not expected or saved.get("checks", {}).keys() != expected.keys():
        raise ValueError(f"{spec.name}: incomplete set of recorded expectations")
    for path, (value, tol) in expected.items():
        row = saved["checks"][path]
        if row.get("absolute_tolerance") != tol or "expected" not in row or "actual" not in row:
            raise ValueError(f"{spec.name} {path}: incomplete result or changed tolerance")
        check_value(spec.name, path, row["expected"], value, 0.0)
        check_value(spec.name, path, row["actual"], value, tol)


def record(spec: Any, workspace: Path) -> dict:
    from cad_for_ai.plugins.contract import normalize_envelope, resolve_path, run_example

    sample = spec.examples[0]
    workspace.mkdir()
    params = dict(sample.params)
    setup = prepare(spec.name, params, workspace)
    run = run_example(spec, params, workspace=workspace, setup=sample.setup, result_from=sample.result_from)
    if run.skipped:
        raise RuntimeError(run.skipped)
    if not run.env or not run.env.ok:
        raise RuntimeError(f"{spec.name} failed: {run.full.get('error')}")
    data = run.full.get("data", {})
    checked = {}
    for path, (expected, tol) in sample.expect.items():
        actual = resolve_path(data, path)
        check_value(spec.name, path, actual, expected, tol)
        checked[path] = {"expected": expected, "actual": actual, "absolute_tolerance": tol}
    volatile = [k for k, m in spec.returns.items() if m.volatile]
    out = normalize_envelope(run.rendered(), volatile)
    if spec.name in {"meta.doctor", "slice.detect"}:
        out.pop("summary", None)
    result = {"example_key": example_key(spec), "envelope": out, "checks": checked}
    if setup:
        result["setup"] = setup
    encoded = json.dumps(result, allow_nan=False)
    for private in (str(Path.home()), str(ROOT), str(workspace.parent)):
        for path in (private, Path(private).as_posix()):
            if json.dumps(path)[1:-1].lower() in encoded.lower():
                raise ValueError(f"machine-specific path in {spec.name}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*", help="run only these operation names")
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify the recorded inputs and rerun expectations without writing the snapshot",
    )
    parser.add_argument("--live-tools", action="store_true", help="include installed slicer discovery and live slicing")
    args = parser.parse_args()
    saved = json.loads(SNAPSHOT.read_text("utf8")) if SNAPSHOT.is_file() else {}
    failed = []
    skipped = []
    completed = comparisons = 0
    os.environ["CADFORAI_ALLOW_PLUGINS"] = "0"
    os.environ["CADFORAI_MAX_WORKERS"] = "2"
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        os.environ["CADFORAI_WORKSPACE"] = str(base)
        reg = Registry(plugins=False, cache_dir=base / "cache")
        with use_registry(reg):
            manifest = reg.manifest()
            if reg.broken:
                raise RuntimeError(reg.broken)
            implemented = {n for n, entry in manifest.items() if entry.stability != "planned"}
            names = list(dict.fromkeys(args.names)) or sorted(implemented)
            if unknown := set(names) - implemented:
                parser.error(f"not a built-in implementation: {sorted(unknown)}")
            if args.check and not args.names and set(saved) != implemented:
                parser.error("the saved example inventory differs from the installed implementations")
            for name in names:
                spec = reg.get(name)
                try:
                    if not spec.examples or not spec.examples[0].expect:
                        raise ValueError("the first example needs an expectation")
                    if args.check:
                        verify_record(spec, saved.get(name, {}))
                    if name in {"slice.detect", "slice.run"} and not args.live_tools:
                        print(name, "SKIP (enable --live-tools)", flush=True)
                        skipped.append(name)
                        continue
                    result = record(spec, base / name)
                    completed += 1
                    comparisons += len(result["checks"])
                    if not args.check:
                        saved[name] = result
                except (KeyError, ValueError, RuntimeError) as err:
                    failed.append(name)
                    print(name, err, flush=True)
                else:
                    print(name, "OK", flush=True)
    if not args.check and not failed:
        from cad_for_ai.core.workspace import atomic_write

        if not args.names:
            saved = {n: item for n, item in saved.items() if n in names}
        atomic_write(SNAPSHOT, (json.dumps(saved, sort_keys=True, indent=2, allow_nan=False) + "\n").encode())
    print(f"{completed} examples, {comparisons} comparisons, {len(skipped)} skipped, {len(failed)} failures")
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())

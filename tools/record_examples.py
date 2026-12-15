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
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def prepare(name: str, params: dict, workspace: Path) -> str:
    """Supply prerequisite files and real result IDs for the manual examples."""
    from cad_for_ai import call

    if name == "sketch.from_image":
        from PIL import Image

        image = Image.new("L", (220, 120), 255)
        image.paste(0, (10, 10, 210, 110))
        image.save(workspace / params["path"])
        return "Use a 220 by 120 pixel white drawing.png with a black 200 by 100 pixel rectangle centered in it."
    if name == "report.diff":
        for key, model in (("a", "fixture:cube"), ("b", "fixture:box")):
            result = call("measure.summary", model=model, workspace=workspace)
            result.unwrap()
            params[key] = result.id
        return "Replace a and b with result IDs from measure.summary on fixture:cube and fixture:box in the same workspace."
    if name == "report.regress":
        result = call("asm.interference", asm="fixture:asm_hinge", pose={"hinge": 0}, workspace=workspace)
        result.unwrap()
        params["from_result"] = result.id
        return "Replace from_result with the result ID from asm.interference on fixture:asm_hinge with the hinge at 0 degrees. The closed lid touches the base, so the gap assertion fails."
    return ""


def record(spec: Any, workspace: Path) -> dict:
    from cad_for_ai.plugins.contract import normalize_envelope, resolve_path, run_example

    sample = spec.examples[0]
    workspace.mkdir()
    params = dict(sample.params)
    setup = prepare(spec.name, params, workspace)
    run = run_example(spec, params, workspace=workspace, setup=sample.setup)
    if run.skipped:
        raise RuntimeError(run.skipped)
    if not run.env or not run.env.ok:
        raise RuntimeError(f"{spec.name} failed: {run.full.get('error')}")
    data = run.full.get("data", {})
    checked = {}
    for path, (expected, tol) in sample.expect.items():
        actual = resolve_path(data, path)
        valid = (
            math.isclose(actual, expected, rel_tol=0, abs_tol=tol)
            if isinstance(expected, (int, float)) and not isinstance(expected, bool)
            else actual == expected
        )
        if not valid:
            raise ValueError(f"{spec.name} {path}: expected {expected} +/- {tol}, got {actual}")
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
    parser.add_argument("names", nargs="*", help="update only these operation names")
    parser.add_argument("--live-tools", action="store_true", help="also invoke the installed slicer")
    args = parser.parse_args()
    saved = json.loads(SNAPSHOT.read_text("utf8")) if SNAPSHOT.is_file() else {}
    failed = []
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
            names = args.names or sorted(n for n, entry in manifest.items() if entry.stability != "planned")
            for name in names:
                if name == "slice.run" and not args.live_tools:
                    continue
                spec = reg.get(name)
                try:
                    saved[name] = record(spec, base / name)
                except (KeyError, ValueError, RuntimeError) as err:
                    failed.append(name)
                    print(name, err, flush=True)
                else:
                    print(name, "OK", flush=True)
    if not args.names:
        saved = {n: item for n, item in saved.items() if n in names}
    SNAPSHOT.write_text(json.dumps(saved, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"{len(saved)} recorded, {len(failed)} failures")
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())

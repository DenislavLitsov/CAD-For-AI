"""The golden-file runner (sections 7.6 and 12.3): example envelopes of every op stored in tests/golden/<op>.json.

A golden file holds, per example of the op, its params and its normal-detail envelope without `meta`, without the
result id (it carries the op's code digest) and without metrics declared volatile; result, job and plugin ids
inside strings become "r:<id>". Files are compared in one lane only (ubuntu, Python 3.14, B-rep installed: see
`golden_lane`), and written only on request: `pytest tests/contract/test_golden.py --update-golden` (or the
environment variable CADFORAI_UPDATE_GOLDEN=1). Changing an existing file needs a "results changed" line naming the
op in CHANGELOG.md; a new file needs none.

    {"cadforai": 1, "op": "measure.mass", "version": "1.0.0",
     "examples": [{"params": {"model": "fixture:cube"}, "envelope": {"ok": true, "op": "measure.mass@1.0.0", ...}}]}
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

__all__ = [
    "GOLDEN_DIR",
    "UPDATE_ENV",
    "GoldenError",
    "GoldenSkip",
    "changelog_allows",
    "compare",
    "compute",
    "diff",
    "dumps",
    "golden_lane",
    "golden_path",
    "load",
    "update",
    "update_requested",
]

GOLDEN_DIR = "tests/golden"
UPDATE_ENV = "CADFORAI_UPDATE_GOLDEN"
LANE_ENV = "CADFORAI_GOLDEN"  # 1: compare here too (outside the golden lane); 0: never compare
FORMAT = 1


class GoldenError(Exception):
    """A golden file cannot be written or compared: an example fails, or an existing file would change without a
    "results changed" line."""


class GoldenSkip(Exception):
    """An op's examples cannot run here (a missing extra or external tool): nothing to compare or write."""


def golden_path(op: str, root: str | Path) -> Path:
    """tests/golden/<op>.json under the repository (or plugin project) root."""
    return Path(root) / GOLDEN_DIR / f"{op}.json"


def update_requested(config: Any = None) -> bool:
    """True when golden files may be written: pytest's --update-golden option (when `config` is given and the
    option is registered) or CADFORAI_UPDATE_GOLDEN=1."""
    if os.environ.get(UPDATE_ENV, "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    if config is not None:
        try:
            return bool(config.getoption("update_golden"))
        except (ValueError, AttributeError):
            return False
    return False


def golden_lane() -> bool:
    """True in the one lane that compares golden files: Linux, Python 3.14, build123d and OCP installed; the
    variable CADFORAI_GOLDEN=1 forces comparisons anywhere, 0 turns them off."""
    forced = os.environ.get(LANE_ENV, "").strip().lower()
    if forced in ("1", "true", "yes", "on"):
        return True
    if forced in ("0", "false", "no", "off"):
        return False
    brep = all(importlib.util.find_spec(m) is not None for m in ("build123d", "OCP"))
    return sys.platform.startswith("linux") and sys.version_info[:2] == (3, 14) and brep


def compute(op: str, *, workspace: Path | None = None) -> dict[str, Any] | None:
    """The golden content of op `op` from running its examples now (None for reserved contracts and ops without
    examples). Raises GoldenSkip when an example needs a missing extra or tool here, and GoldenError when an
    example fails (an error envelope is never recorded as the expected output)."""
    from cad_for_ai.plugins.contract import _manual, _volatile, normalize_envelope, run_example, spec_of

    spec = spec_of(op)
    examples = [ex for ex in spec.examples if not _manual(ex)]
    if spec.stability == "planned" or not examples:
        return None
    volatile = _volatile(spec)
    entries = []
    for i, ex in enumerate(examples, 1):
        record = run_example(
            spec, ex.params, workspace=workspace, label=f"example {i}", setup=ex.setup, result_from=ex.result_from
        )
        if record.skipped:
            raise GoldenSkip(record.skipped)
        env = record.env
        if env is None or not env.ok:
            code = env.error.code if env is not None and env.error is not None else "no envelope"
            msg = env.error.msg if env is not None and env.error is not None else ""
            raise GoldenError(
                f"{op}: example {i} fails ({code} {msg}); fix it before comparing or writing golden files"
            )
        rendered = record.rendered("normal")
        if op == "meta.doctor":
            # The entire summary is a rendering of volatile interpreter, extra and tool versions.
            rendered.pop("summary", None)
        entry = {"params": _jsonable(dict(ex.params)), "envelope": normalize_envelope(rendered, volatile)}
        if ex.setup:
            entry["setup"] = _jsonable(ex.setup)
        if ex.result_from:
            entry["result_from"] = dict(ex.result_from)
        entries.append(entry)
    return {"cadforai": FORMAT, "op": spec.name, "version": spec.version, "examples": entries}


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=lambda v: list(v) if isinstance(v, (set, tuple)) else str(v)))


def dumps(content: Mapping[str, Any]) -> str:
    """The file text: indented ASCII JSON with a final newline (readable diffs)."""
    return json.dumps(content, indent=1, ensure_ascii=True) + "\n"


def load(op: str, root: str | Path) -> dict[str, Any] | None:
    """The stored golden content of `op`, or None when there is no file."""
    path = golden_path(op, root)
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def diff(expected: Any, actual: Any, path: str = "") -> list[str]:
    """Leaf paths where two golden contents differ ("examples[0].envelope.data.mass_g: 1.24 -> 1.25")."""
    out: list[str] = []
    if isinstance(expected, Mapping) and isinstance(actual, Mapping):
        for key in list(expected) + [k for k in actual if k not in expected]:
            sub = f"{path}.{key}" if path else str(key)
            if key not in actual:
                out.append(f"{sub}: removed")
            elif key not in expected:
                out.append(f"{sub}: added")
            else:
                out += diff(expected[key], actual[key], sub)
        return out
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}: {len(expected)} items -> {len(actual)}"]
        for i, (a, b) in enumerate(zip(expected, actual)):
            out += diff(a, b, f"{path}[{i}]")
        return out
    if expected != actual:
        out.append(f"{path}: {json.dumps(expected)[:60]} -> {json.dumps(actual)[:60]}")
    return out


def compare(op: str, root: str | Path, *, workspace: Path | None = None) -> list[str]:
    """The differences between `op`'s golden file and its examples now ([] when equal); a missing file is one
    difference naming the command that writes it."""
    actual = compute(op, workspace=workspace)
    expected = load(op, root)
    if actual is None:
        return [] if expected is None else [f"{GOLDEN_DIR}/{op}.json exists but the op has no runnable examples"]
    if expected is None:
        return [f"no {GOLDEN_DIR}/{op}.json: run pytest tests/contract/test_golden.py --update-golden"]
    return diff(expected, actual)


_CHANGED_RE = re.compile(r"results?\s+changed", re.IGNORECASE)


def changelog_allows(op: str, text: str) -> bool:
    """True when the changelog text has a line saying "results changed" that names `op`."""
    for line in text.splitlines():
        if _CHANGED_RE.search(line) and re.search(rf"(?<![\w.]){re.escape(op)}(?![\w])", line):
            return True
    return False


def update(op: str, root: str | Path, *, workspace: Path | None = None, changelog: Path | None = None) -> str:
    """Write `op`'s golden file from its examples now: "created", "updated", "unchanged" or "none" (no runnable
    examples; a stale file is left for review). Changing an existing file needs a "results changed" line naming
    the op in `changelog` (default <root>/CHANGELOG.md), else GoldenError."""
    actual = compute(op, workspace=workspace)
    path = golden_path(op, root)
    if actual is None:
        return "none"
    expected = load(op, root)
    if expected == actual:
        return "unchanged"
    if expected is not None:
        log = changelog or Path(root) / "CHANGELOG.md"
        text = log.read_text(encoding="utf-8") if log.is_file() else ""
        if not changelog_allows(op, text):
            changes = diff(expected, actual)
            raise GoldenError(
                f"{op}: results changed ({'; '.join(changes[:3])}); add a line naming {op} with "
                f'"results changed" to {log.name} before --update-golden'
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(dumps(actual), encoding="utf-8")
    os.replace(tmp, path)
    return "created" if expected is None else "updated"

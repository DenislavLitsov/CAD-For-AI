"""Regression files (section 8.15): checks.cadforai.json (and .yaml) in a workspace and
tests/regression/cases/R-*.json in this repository share one format:
{"cadforai": 1, "cases": [{"id", "title", "op", "with", "assert": [expr], "near_policy", "source"}]}.

A case runs its op with `with`; each assertion is judged over the case's envelope (data, checks, verdict, findings,
models, files, ok, error, warn, summary; a bare metric name reads data.<name>) with the near band of the op's
accuracy and the case's near_policy, which defaults to fail: a regression that drifts inside the accuracy band on
the failing side fails. A case whose op errors is judged on its error envelope (ok == False, error.code == ...).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cad_for_ai.core.errors import CadError

__all__ = ["DEFAULT_FILE", "CaseOutcome", "next_case_id", "read_cases", "run_case", "write_cases"]

DEFAULT_FILE = "checks.cadforai.json"
_ID_NUM_RE = re.compile(r"^R-(\d+)$")


def read_cases(path: Path, source: str = "") -> dict[str, Any]:
    """The regression document of `path` (JSON or YAML), validated as regression-1 (E_SCHEMA_INVALID listing every
    problem; a duplicate case id is a problem too)."""
    from cad_for_ai.core.schemas import validate
    from cad_for_ai.pipeline import schema as _schema  # noqa: F401 - registers regression-1
    from cad_for_ai.pipeline.load import read_document

    doc, problems = read_document(path, source or path.name)
    if problems:
        raise CadError("E_SCHEMA_INVALID", f"{source or path.name}: " + "; ".join(problems), "fix the file")
    validate(doc, "regression-1", source=source or path.name)
    ids = [str(c.get("id")) for c in doc.get("cases", [])]
    dups = sorted({i for i in ids if ids.count(i) > 1})
    if dups:
        raise CadError(
            "E_SCHEMA_INVALID",
            f"{source or path.name}: duplicate case ids {dups[:5]}",
            "give every case its own id",
        )
    return dict(doc)


def write_cases(path: Path, doc: Mapping[str, Any]) -> None:
    """Write a regression document as indented ASCII JSON (committed files diff well), atomically."""
    from cad_for_ai.core.workspace import atomic_write

    text = json.dumps(dict(doc), indent=2, ensure_ascii=True) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, text.encode("ascii"))


def next_case_id(cases: Sequence[Mapping[str, Any]]) -> str:
    """ "R-0001", "R-0002", ...: one more than the largest R-<n> id of the file (never reused)."""
    numbers = [int(m.group(1)) for c in cases if (m := _ID_NUM_RE.match(str(c.get("id", ""))))]
    n = max(numbers, default=0) + 1
    return f"R-{max(n, len(cases) + 1):04d}"


@dataclass
class CaseOutcome:
    """The judgement of one case: status (worst assertion), its assertions, the envelope id."""

    id: str
    status: str
    outcomes: list[Any] = field(default_factory=list)
    rid: str | None = None
    error: str | None = None
    accuracy: dict[str, Any] = field(default_factory=dict)

    def worst(self) -> Any:
        """The outcome that set the status (the first among equals)."""
        from cad_for_ai.lib.intent.compile import STATUS_ORDER

        if not self.outcomes:
            return None
        return min(self.outcomes, key=lambda o: STATUS_ORDER.get(o.status, 99))


def run_case(case: Mapping[str, Any], call: Callable[[str, dict[str, Any]], Mapping[str, Any]]) -> CaseOutcome:
    """Run one case: `call(op, params)` returns the case's full envelope (an error envelope for op errors)."""
    from cad_for_ai.lib.intent.compile import assess, result_env, worst_status

    cid = str(case.get("id"))
    policy = str(case.get("near_policy") or "fail")
    full = call(str(case.get("op")), dict(case.get("with") or {}))
    env = result_env(full)
    accuracy = dict(full.get("accuracy") or {}) if isinstance(full, Mapping) else {}
    outcomes = [assess(str(src), env, accuracy=accuracy, near_policy=policy, sev="fail") for src in case["assert"]]
    status = worst_status([o.status for o in outcomes])
    error = None
    if isinstance(full, Mapping) and not full.get("ok", True):
        err = full.get("error") or {}
        error = f"{err.get('code')}: {err.get('msg')}" if isinstance(err, Mapping) else str(err)
    return CaseOutcome(cid, status, outcomes, str(full.get("id") or "") or None, error, accuracy)

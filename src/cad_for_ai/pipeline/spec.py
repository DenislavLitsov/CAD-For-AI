"""The pipeline data model (section 5.2): a validated Pipeline with its Steps, and the constants of the format."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "FORMAT_VERSION",
    "ID_RE",
    "NAME_RE",
    "RESERVED_IDS",
    "STEP_KEYS",
    "Pipeline",
    "Step",
]

FORMAT_VERSION = 1
ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")  # step ids become feature ids (4.9)
NAME_RE = re.compile(r"^[a-z0-9_-]+$")
SAVE_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
RESERVED_IDS = ("vars", "item", "inputs", "steps", "baseline", "run", "matrix")
STEP_KEYS = (
    "op",
    "with",
    "assert",
    "needs",
    "foreach",
    "when",
    "save",
    "timeout_s",
    "retries",
    "repeat",
    "continue",
)
TOP_KEYS = (
    "cadforai",
    "name",
    "description",
    "vars",
    "defaults",
    "matrix",
    "baseline",
    "plugins",
    "steps",
    "outputs",
    "op",
    "inputs",
    "returns",
)
STEP_OPTION_DEFAULTS = ("timeout_s", "retries")  # keys of `defaults` that set step options


@dataclass
class Step:
    """One step of a pipeline file (before foreach and matrix expansion)."""

    id: str
    op: str
    params: dict[str, Any] = field(default_factory=dict)
    asserts: list[str] = field(default_factory=list)
    needs: list[str] = field(default_factory=list)
    foreach: dict[str, Any] | None = None
    when: str | None = None
    save: str | None = None
    timeout_s: float | None = None
    retries: int = 0
    repeat: int = 1
    cont: bool = True
    deps: set[str] = field(default_factory=set)  # step ids it depends on ($ refs, needs, expression names)


@dataclass
class Pipeline:
    """A validated pipeline (or the body of a composite op)."""

    name: str
    steps: dict[str, Step]
    description: str = ""
    vars: dict[str, Any] = field(default_factory=dict)
    defaults: dict[str, Any] = field(default_factory=dict)  # op parameter defaults (layer 6 of 4.13)
    step_timeout_s: float | None = None
    step_retries: int = 0
    matrix: dict[str, list[Any]] | None = None
    baseline: str | None = None
    plugins: list[str] = field(default_factory=list)
    outputs: dict[str, Any] = field(default_factory=dict)
    source: str = "inline"  # "file:<workspace-relative path>" or "inline"
    op: dict[str, Any] | None = None  # composite op header
    inputs: dict[str, Mapping[str, Any]] = field(default_factory=dict)
    returns: dict[str, Mapping[str, Any]] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)
    var_reads: set[str] = field(default_factory=set)  # var names its $vars refs and expressions read

    def order(self) -> list[str]:
        """Step ids in a dependency order (file order among independent steps)."""
        done: list[str] = []
        seen: set[str] = set()
        remaining = list(self.steps)
        while remaining:
            progressed = False
            for sid in list(remaining):
                if self.steps[sid].deps <= seen:
                    done.append(sid)
                    seen.add(sid)
                    remaining.remove(sid)
                    progressed = True
            if not progressed:  # a cycle (validation reports it); keep file order
                done += remaining
                break
        return done

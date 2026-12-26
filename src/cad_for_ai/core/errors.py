"""Errors and warnings of section 4.8: CadError, the E_*/W_* code registry, finding codes and exception mapping.

Ops raise `CadError(code, msg, fix, ...)`; the runtime turns it into the `error` object of the envelope (4.7) and
`call()` never raises it. Codes are registered by the module that raises them (`register_error`, `register_finding`,
both exported by `cad_for_ai.plugin`); plugins use E_X_<PLUGIN>_* / W_X_<PLUGIN>_* and X_<PLUGIN>_* finding codes.
The core codes of the table in 4.8 are registered when this module is imported.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from cad_for_ai.core.extensions import record_extension

__all__ = [
    "BED_FIT_DOC",
    "CODES",
    "ERROR_EXITS",
    "EXIT_MEANINGS",
    "FINDINGS",
    "REF_SYNTAX_FIX",
    "CadError",
    "CodeInfo",
    "ErrorInfo",
    "FindingInfo",
    "code_info",
    "exit_for",
    "register_error",
    "register_finding",
    "registered_by",
    "size_unit",
    "wrap",
]

# Shared finding text for placement and manufacturing checks.
BED_FIT_DOC = "the model does not fit the build volume (size: the overshoot)"

# CLI exit codes (section 5.1); E_* codes use 2-7 or 10, warnings 0.
EXIT_MEANINGS: Mapping[int, str] = MappingProxyType(
    {
        0: "ok with verdict pass, warn or none",
        1: "verdict fail or incomplete, or a failed assertion",
        2: "usage",
        3: "model or reference",
        4: "missing dependency, tool or plugin",
        5: "external tool failed",
        6: "timeout, cancel or size limit",
        7: "planned op",
        10: "internal",
    }
)
ERROR_EXITS: frozenset[int] = frozenset({2, 3, 4, 5, 6, 7, 10})
# The fix of E_REF_SYNTAX: self-contained (public output never points at the design documents).
REF_SYNTAX_FIX = (
    "fix the reference at the reported column (models: name, name@v2, parts/x.stl, fixture:box:x_mm=10,y_mm=5, "
    "r:<id>; entities: model::faces(type=cyl)); quote selectors in YAML and shells"
)


class CadError(Exception):
    """The one exception ops raise: a registered code, a message and a fix (rules of section 4.8).

    Parameter errors carry `param`, `allowed` and a `retry` patch when the correction is unambiguous; reference
    errors carry up to 5 `candidates` rows. `call()` never raises it: an ok=false envelope carries it instead.
    """

    def __init__(
        self,
        code: str,
        msg: str,
        fix: str | None = None,
        *,
        param: str | None = None,
        retry: Mapping[str, Any] | None = None,
        did_you_mean: Sequence[str] = (),
        allowed: Sequence[Any] | None = None,
        candidates: Sequence[Mapping[str, Any]] = (),
        log: str | None = None,
    ) -> None:
        super().__init__(code, msg)
        self.code = code
        self.msg = msg
        self.fix = fix
        self.param = param
        self.retry: dict[str, Any] | None = dict(retry) if retry is not None else None
        self.did_you_mean: tuple[str, ...] = tuple(did_you_mean)
        self.allowed: tuple[Any, ...] | None = tuple(allowed) if allowed is not None else None
        self.candidates: tuple[dict[str, Any], ...] = tuple(dict(row) for row in candidates)
        self.log = log

    def __str__(self) -> str:
        text = f"{self.code}: {self.msg}"
        return f"{text} (fix: {self.fix})" if self.fix else text

    def to_dict(self) -> dict[str, Any]:
        """The Error object of section 4.7: code msg fix param retry did_you_mean allowed candidates log, in this
        order; null and empty values omitted; candidates as a Table {"cols", "rows"}."""
        return ErrorInfo.from_error(self).to_dict()


@dataclass(frozen=True)
class CodeInfo:
    """A registered E_*/W_* code: CLI exit code, default fix, one-line doc; critical warnings and their marker."""

    code: str
    exit: int
    fix: str
    doc: str
    critical: bool = False
    marker: str | None = None


@dataclass(frozen=True)
class FindingInfo:
    """A registered finding code "<DOMAIN>_<NAME>" and the unit of its `size` (unit symbol or "count")."""

    code: str
    unit: str
    doc: str


@dataclass(frozen=True)
class ErrorInfo:
    """The error of an ok=false envelope (`Envelope.error`); the same fields as CadError."""

    code: str
    msg: str
    fix: str | None = None
    param: str | None = None
    retry: Mapping[str, Any] | None = None
    did_you_mean: tuple[str, ...] = ()
    allowed: tuple[Any, ...] | None = None
    candidates: tuple[Mapping[str, Any], ...] = ()
    log: str | None = None

    @classmethod
    def from_error(cls, err: CadError) -> ErrorInfo:
        """The ErrorInfo of a raised CadError."""
        return cls(
            code=err.code,
            msg=err.msg,
            fix=err.fix,
            param=err.param,
            retry=MappingProxyType(dict(err.retry)) if err.retry is not None else None,
            did_you_mean=tuple(err.did_you_mean),
            allowed=tuple(err.allowed) if err.allowed is not None else None,
            candidates=tuple(MappingProxyType(dict(row)) for row in err.candidates),
            log=err.log,
        )

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> ErrorInfo:
        """Read an Error object (section 4.7); candidates may be a Table {"cols", "rows"} or a list of rows."""
        candidates = d.get("candidates") or ()
        if isinstance(candidates, Mapping):
            cols = list(candidates.get("cols", ()))
            candidates = [dict(zip(cols, row)) for row in candidates.get("rows", ())]
        retry = d.get("retry")
        allowed = d.get("allowed")
        return cls(
            code=str(d["code"]),
            msg=str(d.get("msg", "")),
            fix=d.get("fix"),
            param=d.get("param"),
            retry=MappingProxyType(dict(retry)) if retry is not None else None,
            did_you_mean=tuple(d.get("did_you_mean") or ()),
            allowed=tuple(allowed) if allowed is not None else None,
            candidates=tuple(MappingProxyType(dict(row)) for row in candidates),
            log=d.get("log"),
        )

    def to_dict(self) -> dict[str, Any]:
        """The Error object of section 4.7 with null and empty values omitted (key order fixed)."""
        out: dict[str, Any] = {"code": self.code, "msg": self.msg}
        if self.fix:
            out["fix"] = self.fix
        if self.param:
            out["param"] = self.param
        if self.retry:
            out["retry"] = dict(self.retry)
        if self.did_you_mean:
            out["did_you_mean"] = list(self.did_you_mean)
        if self.allowed:
            out["allowed"] = list(self.allowed)
        if self.candidates:
            out["candidates"] = _table(self.candidates)
        if self.log:
            out["log"] = self.log
        return out

    def to_error(self) -> CadError:
        """A CadError with these fields (what Envelope.unwrap raises)."""
        return CadError(
            self.code,
            self.msg,
            self.fix,
            param=self.param,
            retry=self.retry,
            did_you_mean=self.did_you_mean,
            allowed=self.allowed,
            candidates=self.candidates,
            log=self.log,
        )


CODES: dict[str, CodeInfo] = {}
FINDINGS: dict[str, FindingInfo] = {}
_CODE_OWNERS: dict[str, str] = {}
_FINDING_OWNERS: dict[str, str] = {}

_CODE_RE = re.compile(r"^[EW]_[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$")
_FINDING_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$")


def register_error(
    code: str, *, exit: int, fix: str, doc: str, critical: bool = False, marker: str | None = None
) -> None:
    """Register an E_* or W_* code (plugins: E_X_<PLUGIN>_* / W_X_<PLUGIN>_*).

    E_* codes take exit 2-7 or 10 (section 5.1), W_* codes exit 0. critical=True (warnings only) keeps the code at
    every detail level and in fields= projections and appends `marker` to generated summaries. Registering the same
    values again is a no-op; different values from another module raise ValueError.
    """
    problems: list[str] = []
    if not _CODE_RE.match(code):
        problems.append("the code must match E_<NAME> or W_<NAME> (A-Z, 0-9 and _)")
    if code.startswith("E_"):
        if exit not in ERROR_EXITS:
            problems.append(f"exit must be one of {sorted(ERROR_EXITS)} for an error code")
        if critical or marker is not None:
            problems.append("critical and marker apply to warnings only")
    elif code.startswith("W_") and exit != 0:
        problems.append("warnings use exit 0")
    if marker is not None and not critical:
        problems.append("a marker needs critical=True")
    problems += _text_problems(fix=fix, doc=doc, marker=marker or "")
    if problems:
        raise ValueError(f"register_error({code!r}): " + "; ".join(problems))
    info = CodeInfo(code=code, exit=exit, fix=fix, doc=doc, critical=critical, marker=marker)
    _store(CODES, _CODE_OWNERS, code, info, _caller_module())


def register_finding(code: str, *, unit: str, doc: str) -> None:
    """Register a finding code "<DOMAIN>_<NAME>" (plugins: "X_<PLUGIN>_*"); `unit` is the unit of Finding.size.

    Registering the same values again is a no-op; different values from another module raise ValueError.
    """
    problems: list[str] = []
    if not _FINDING_RE.match(code) or code.startswith(("E_", "W_")):
        problems.append("the code must match <DOMAIN>_<NAME> (A-Z, 0-9 and _), not E_* or W_*")
    if not unit:
        problems.append("unit must be a unit symbol or 'count'")
    problems += _text_problems(doc=doc)
    if problems:
        raise ValueError(f"register_finding({code!r}): " + "; ".join(problems))
    _store(FINDINGS, _FINDING_OWNERS, code, FindingInfo(code=code, unit=unit, doc=doc), _caller_module())


def size_unit(code: str, unit: str | None, value: object) -> str | None:
    """The unit of a finding's size: the one its code declares (None: unknown code). The finding's own `unit` belongs to
    its value and limit; without a value it is that of the size."""
    if unit and value is None:
        return unit
    info = FINDINGS.get(code)
    return info.unit if info is not None else None


def registered_by(code: str) -> str | None:
    """The module that registered an error, warning or finding code (for the manifest's extension index)."""
    return _CODE_OWNERS.get(code) or _FINDING_OWNERS.get(code)


def wrap(exc: BaseException, *, op: str) -> CadError:
    """Map any exception to a CadError: the one mapping place of section 4.8.

    ManifoldError / Error enum, OCP Standard_Failure and StdFail_NotDone, build123d ValueError, ImportError /
    ModuleNotFoundError / OSError "DLL load failed" -> E_DEP_MISSING naming the module and its extra (a module of
    cad_for_ai itself, or a package that is there but was loaded only in part -> E_INTERNAL), OSError,
    subprocess errors, MemoryError -> their codes; unmapped -> E_INTERNAL with the traceback written to
    .cadforai/logs/<fs id>.txt (never inlined). A CadError with an unknown code is looked up through the manifest's
    extension index; still unknown -> exit 10.

    The returned error's `__cause__` is the original exception, so the runtime can write the traceback to the log
    file named in `log` (the message never inlines it).
    """
    if isinstance(exc, CadError):
        return exc
    err = _map(exc, op)
    err.__cause__ = exc
    return err


def code_info(code: str) -> CodeInfo | None:
    """The registered E_*/W_* code, looked up through the manifest's extension index when this process has not
    imported its owner yet; None when it is unknown (CLI exit 10, a contract-kit failure)."""
    info = CODES.get(code)
    if info is not None:
        return info
    try:
        from cad_for_ai.core.registry import active

        found = active().extension("code", code)
    except Exception:  # noqa: BLE001 - the registry must never turn an error report into a crash
        return None
    return found if isinstance(found, CodeInfo) else None


def exit_for(code: str) -> int:
    """The CLI exit code of an error code (section 5.1): its registered exit, else 10."""
    info = code_info(code)
    return info.exit if info is not None else 10


# Top-level module -> (requirement or extra, install command) for E_DEP_MISSING fixes (vocabulary of section 2.2).
_HARD_DEPS = frozenset({"numpy", "scipy", "manifold3d", "trimesh", "shapely", "skimage", "networkx"})
_EXTRA_OF = {
    "OCP": "brep",
    "build123d": "brep",
    "pyvista": "render",
    "vtk": "render",
    "yaml": "yaml",
    "mcp": "mcp",
    "psutil": "affinity",
    "pytest": "plugin-dev",
    "hypothesis": "plugin-dev",
    "jsonschema": "plugin-dev",
}
_OCC_PREFIXES = ("Standard_", "StdFail_", "BRep", "Geom", "TopoDS_", "gp_", "Precision")
_MSG_MAX = 120


def _short(text: str, limit: int = _MSG_MAX) -> str:
    text = " ".join(str(text).split())
    text = text.encode("ascii", "replace").decode("ascii")
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _dep_fix(module: str) -> str:
    top = module.split(".")[0]
    extra = _EXTRA_OF.get(top)
    if extra == "brep":
        return "B-rep needs build123d/OCP on Python 3.11-3.14: uv venv -p 3.12 && uv pip install cad-for-ai"
    if extra is not None:
        return f'pip install "cad-for-ai[{extra}]"'
    if top in _HARD_DEPS:
        return "reinstall the package: pip install --force-reinstall cad-for-ai"
    return f"pip install {top} (or use an op that does not need it)"


def _dll_module(text: str) -> str:
    match = re.search(r"while importing ([A-Za-z_][A-Za-z0-9_.]*)", text)
    return match.group(1) if match else "an extension module"


def _innermost_module(exc: BaseException) -> str:
    tb = exc.__traceback__
    name = ""
    while tb is not None:
        name = str(tb.tb_frame.f_globals.get("__name__", ""))
        tb = tb.tb_next
    return name


def _loaded_in_part(exc: BaseException) -> bool:
    """Whether an import failed although nothing is missing: threads that import parts of one package at the same time
    can break each other's import (core.imports), and what is loaded by then can stay as it is until the process ends."""
    if isinstance(exc, KeyError):  # a package that this import needs failed in the other thread and is gone
        return _innermost_module(exc) in ("importlib._bootstrap", "_frozen_importlib")
    return "most likely due to a circular import" in str(exc) or type(exc).__name__ == "_DeadlockError"


def _is_occ(exc: BaseException) -> bool:
    for cls in type(exc).__mro__:
        mod = getattr(cls, "__module__", "") or ""
        if mod == "OCP" or mod.startswith("OCP."):
            return True
        if cls.__name__.startswith(_OCC_PREFIXES) and cls.__name__ != "BaseException":
            return True
    return False


def _map(exc: BaseException, op: str) -> CadError:
    import subprocess

    text = _short(str(exc))
    kind = type(exc).__name__
    if isinstance(exc, KeyboardInterrupt):
        return CadError("E_CANCELLED", f"{op}: interrupted", "run the call again")
    if isinstance(exc, SystemExit):
        return CadError(
            "E_INTERNAL",
            f"{op}: the op called sys.exit({_short(repr(exc.code), 40)})",
            "ops return a Result or raise CadError; they never exit the process",
        )
    if _loaded_in_part(exc):
        return CadError(
            "E_INTERNAL",
            f"{op}: a package was loaded only in part ({kind}: {text})",
            "run the call again; if it fails again, restart the server or program",
        )
    if isinstance(exc, ImportError):
        module = getattr(exc, "name", None) or _dll_module(str(exc))
        if "DLL load failed" in str(exc):
            return CadError(
                "E_DEP_MISSING",
                f"{op}: module '{module}' failed to load ({text})",
                _dep_fix(module),
            )
        if module.split(".")[0] == "cad_for_ai":  # our own fault: nothing to install or reinstall
            return CadError(
                "E_INTERNAL",
                f"{op}: module '{module}' did not load ({text})",
                "run the call again; if it fails again, report it with the log file named in log",
            )
        if isinstance(exc, ModuleNotFoundError) or "No module named" in str(exc):
            return CadError("E_DEP_MISSING", f"{op}: needs module '{module}', which is not installed", _dep_fix(module))
        return CadError(
            "E_DEP_MISSING",
            f"{op}: module '{module}' is installed but unusable ({text})",
            f"upgrade or reinstall {module.split('.')[0]}",
        )
    if isinstance(exc, OSError) and "DLL load failed" in str(exc):
        module = _dll_module(str(exc))
        return CadError("E_DEP_MISSING", f"{op}: module '{module}' failed to load ({text})", _dep_fix(module))
    if isinstance(exc, MemoryError):
        return CadError(
            "E_TOO_LARGE",
            f"{op}: out of memory",
            "reduce the input size or resolution (max_tris, voxel_mm), or raise settings.mem_budget_mb",
        )
    if isinstance(exc, subprocess.TimeoutExpired):
        return CadError("E_TIMEOUT", f"{op}: external program timed out after {exc.timeout:g} s", "raise timeout_s")
    if isinstance(exc, subprocess.CalledProcessError):
        return CadError(
            "E_TOOL_FAILED",
            f"{op}: external program exited with code {exc.returncode}",
            "read the tool log; check the inputs",
        )
    if isinstance(exc, TimeoutError):
        return CadError("E_TIMEOUT", f"{op}: {text or 'timed out'}", "raise timeout_s or run it as a job (--job)")
    if isinstance(exc, OSError):
        where = f" ({_short(str(exc.filename), 80)})" if getattr(exc, "filename", None) else ""
        reason = _short(exc.strerror or text or kind, 80)
        return CadError(
            "E_MODEL_LOAD",
            f"{op}: {kind}: {reason}{where}",
            "check the path, its permissions and the free disk space",
        )
    if (getattr(type(exc), "__module__", "") or "").startswith("manifold3d"):
        return CadError(
            "E_GEOM_OP_FAILED",
            f"{op}: mesh kernel error: {text or kind}",
            "check the inputs for invalid sizes or non-manifold meshes; repair with mesh.repair",
        )
    if _is_occ(exc):
        return CadError(
            "E_GEOM_OP_FAILED",
            f"{op}: B-rep kernel error {kind}: {text}".rstrip(": "),
            "try smaller radii, other edges, or simplify the model (part.heal)",
        )
    if isinstance(exc, ValueError) and _innermost_module(exc).startswith("build123d"):
        return CadError(
            "E_GEOM_OP_FAILED",
            f"{op}: build123d: {text or kind}",
            "check the feature parameters (sizes, radii, edges) against the model",
        )
    return CadError(
        "E_INTERNAL",
        f"{op}: {kind}: {text}" if text else f"{op}: {kind}",
        "report it with the log file named in log",
    )


def _table(rows: Sequence[Mapping[str, Any]]) -> dict[str, list[Any]]:
    cols: list[str] = []
    for row in rows:
        for key in row:
            if key not in cols:
                cols.append(key)
    return {"cols": cols, "rows": [[row.get(col) for col in cols] for row in rows]}


def _text_problems(**texts: str) -> list[str]:
    problems = []
    for name, text in texts.items():
        if name != "marker" and not text.strip():
            problems.append(f"{name} must not be empty")
        if not text.isascii():
            problems.append(f"{name} must be ASCII")
    return problems


def _caller_module() -> str:
    # Frame 0 is this function, 1 the register_* function, 2 the registering module.
    return str(sys._getframe(2).f_globals.get("__name__", ""))


def _store(table: dict[str, Any], owners: dict[str, str], code: str, info: Any, module: str) -> None:
    old = table.get(code)
    if old is not None and old != info and owners.get(code) != module:
        raise ValueError(f"{code} is already registered by {owners.get(code)!r} with other values")
    table[code] = info
    owners.setdefault(code, module)
    record_extension("code", code, info, module=owners[code])


# The core codes of section 4.8: (code, exit, fix, doc, critical, marker). Domain packages register their own.
_CORE_CODES: tuple[tuple[str, int, str, str, bool, str | None], ...] = (
    ("E_OP_UNKNOWN", 2, "find the op with: cadforai ops <task words>", "no op has this name", False, None),
    (
        "E_OP_VERSION",
        2,
        "drop @<major> or use a version shown by cadforai describe",
        "op version not found",
        False,
        None,
    ),
    ("E_PARAM_UNKNOWN", 2, "use the parameter names shown by cadforai describe <op>", "unknown parameter", False, None),
    ("E_PARAM_MISSING", 2, "pass the parameter named in param", "a required parameter is missing", False, None),
    (
        "E_PARAM_TYPE",
        2,
        "pass a value of the type shown by cadforai describe <op>",
        "wrong parameter type",
        False,
        None,
    ),
    ("E_PARAM_RANGE", 2, "pass a value within allowed", "parameter value out of range", False, None),
    ("E_PARAM_CONFLICT", 2, "pass only one of the parameters named", "mutually exclusive parameters", False, None),
    ("E_UNIT_UNKNOWN", 2, "use a unit string listed by meta.units", "unknown unit string", False, None),
    ("E_UNIT_DIMENSION", 2, "use a unit of the dimension the name suffix states", "wrong unit dimension", False, None),
    (
        "E_REF_SYNTAX",
        2,
        REF_SYNTAX_FIX,
        "reference does not parse",
        False,
        None,
    ),
    (
        "E_EXPR_INVALID",
        2,
        "use arithmetic, comparisons, and/or/not, in, abs min max len round sum sqrt sin cos tan, and call names",
        "invalid expression",
        False,
        None,
    ),
    ("E_PIPELINE_INVALID", 2, "fix every listed problem and run again", "invalid pipeline file", False, None),
    ("E_PIPELINE_CYCLE", 2, "remove one of the dependencies listed", "pipeline steps form a cycle", False, None),
    ("E_VIEW_CONFIRM", 2, "confirm in an interactive terminal", "viewer action needs confirmation", False, None),
    ("E_VIEW_AI_BUSY", 3, "confirm the new folder in the viewer", "a following AI is working elsewhere", False, None),
    ("E_VIEW_LOOK_ONLY", 3, "open a writable project", "read-only viewer", False, None),
    ("E_VIEW_CLOSED", 3, "reopen the project", "viewer process closed", False, None),
    ("E_VIEW_WORKER", 3, "retry with a smaller model", "geometry worker stopped or timed out", False, None),
    ("E_VIEW_EXPORT", 3, "check the model with measure.summary", "display export failed", False, None),
    ("E_VIEW_INPUT", 2, "check the model and revision", "invalid viewer request", False, None),
    ("E_VIEW_SESSION", 2, "obtain a fresh local link", "viewer link expired or invalid", False, None),
    ("E_VIEW_HOST", 2, "open the original loopback link", "invalid viewer host", False, None),
    ("E_VIEW_ORIGIN", 2, "use the local viewer", "cross-origin viewer request refused", False, None),
    ("E_VIEW_METHOD", 2, "check the HTTP method", "unsupported viewer request", False, None),
    ("E_VIEW_UI", 4, "build the local viewer assets", "missing viewer UI", False, None),
    (
        "E_WS_GONE",
        2,
        "ask the user to open the project again in the CAD_For_AI viewer",
        "the workspace moved or was deleted",
        False,
        None,
    ),
    (
        "E_WS_NOT_NAMED",
        2,
        "name the folder (--ws DIR, cad_session or cad.session) and repeat the call",
        "ws.gc deletes only in a folder that somebody named",
        False,
        None,
    ),
    (
        "E_PATH_OUTSIDE",
        2,
        "use a path inside the workspace or add settings.allow_roots",
        "path outside the workspace",
        False,
        None,
    ),
    (
        "E_FILE_APART",
        2,
        "open the path that the export returns (files.out, $<step>.files.out), or ask ctx.workspace.path_in after it",
        "inside a check, own code looked for a file where it does not lie in this run, or was to delete an export",
        False,
        None,
    ),
    ("E_PROFILE_NOT_FOUND", 2, "list profiles with: cadforai profile ls <kind>", "no such profile", False, None),
    ("E_PROFILE_INVALID", 2, "fix the listed keys of the profile file", "invalid profile", False, None),
    ("E_SCHEMA_INVALID", 2, "fix the listed problems of the file", "file does not match its schema", False, None),
    ("E_REF_NOT_FOUND", 3, "use a near miss listed, or list names with model.faces", "nothing matches", False, None),
    ("E_REF_AMBIGUOUS", 3, "add a filter such as near= or use a candidate name", "selector is ambiguous", False, None),
    ("E_REF_STALE", 3, "use a stable name or tag instead of a raw index", "raw index of another version", False, None),
    ("E_MODEL_LOAD", 3, "check the path and format, or read it with io.read", "model cannot be loaded", False, None),
    (
        "E_MODEL_INVALID",
        3,
        "repair it with mesh.repair or read it as a surface",
        "invalid model for this op",
        False,
        None,
    ),
    ("E_KERNEL_MISMATCH", 3, "convert it with model.convert", "the op does not accept this model kind", False, None),
    ("E_GEOM_EMPTY", 3, "check outline orientation, operand overlap and cutter size", "empty result", False, None),
    ("E_GEOM_BODIES", 3, "check that the operands touch or overlap as intended", "unexpected body count", False, None),
    (
        "E_GEOM_OP_FAILED",
        3,
        "see msg; try the retry patch, smaller radii or other edges",
        "kernel op failed",
        False,
        None,
    ),
    ("E_CONVERT_TOL", 3, "loosen tol_mm or simplify the model", "conversion missed its tolerance", False, None),
    ("E_UNITS_AMBIGUOUS", 3, "pass units= explicitly", "file units cannot be determined", False, None),
    ("E_DEP_MISSING", 4, "install the extra named in msg", "an optional dependency is missing", False, None),
    ("E_TOOL_MISSING", 4, "install the program or set tools.<name>.exe", "external program not found", False, None),
    ("E_PLUGIN", 4, "read the log; run cadforai plugin test on the plugin", "a plugin failed to load", False, None),
    ("E_PLUGIN_INCOMPATIBLE", 4, "upgrade the plugin or cad-for-ai", "plugin declares another API", False, None),
    ("E_OP_CONFLICT", 4, "pick one provider in config providers", "several providers of one interface", False, None),
    (
        "E_SCRIPTS_DISABLED",
        4,
        "set allow_scripts or start with --allow-scripts",
        "design scripts disabled",
        False,
        None,
    ),
    ("E_TOOL_FAILED", 5, "read the tool log named in log", "external program failed", False, None),
    ("E_TOOL_NO_OUTPUT", 5, "read the tool log; check the inputs", "external program wrote no output", False, None),
    ("E_TOOL_SUSPECT", 5, "read msg and the tool log", "external program output failed a guard", False, None),
    ("E_TIMEOUT", 6, "raise timeout_s or run it as a job (--job)", "the call timed out", False, None),
    ("E_CANCELLED", 6, "run the call again", "the call was cancelled", False, None),
    ("E_TOO_LARGE", 6, "reduce the input or raise the limit named in msg", "input over a size limit", False, None),
    ("E_NOT_IMPLEMENTED", 7, "cadforai plugin new x.<you> --implements <op>", "a reserved contract", False, None),
    ("E_INTERNAL", 10, "report it with the log file named in log", "unexpected exception (a bug)", False, None),
    ("W_AUTO_TESSELLATED", 0, "pass a mesh, or accept accuracy.abs_mm", "a B-rep was tessellated", True, "tessellated"),
    ("W_UNITS_ASSUMED", 0, "pass units= when reading the file", "unitless file read as mm", True, "units assumed"),
    ("W_SLIVERS_REMOVED", 0, "check operands for coincident faces", "tiny bodies removed", True, "slivers removed"),
    ("W_BODIES_CHANGED", 0, "check that the result has the intended bodies", "body count changed", False, None),
    ("W_NAMES_RESET", 0, "re-tag the result with model.tag", "entity names were reset (hull, minkowski)", False, None),
    ("W_TAG_LOST", 0, "re-create the tag with model.tag", "a tag no longer resolves", True, "tag lost"),
    ("W_INTENT_LOST", 0, "re-add the intent with model.intent", "an intent lost its targets", True, "intent lost"),
    (
        "W_INTENT_PARTIAL",
        0,
        "add an intent for the new faces when they matter as well",
        "new faces match the filter of an intent that stays on the faces it was put on",
        True,
        "intent partial",
    ),
    ("W_NO_INTENTS", 0, "add intents with model.intent", "the model has no intents", True, "no intents"),
    ("W_REF_UNSTABLE", 0, "use stable names or tags", "resolved by fingerprint or raw index", False, None),
    (
        "W_KERNEL_DOWNGRADE",
        0,
        "install the B-rep kernel or accept the accuracy",
        "a less exact kernel was used",
        True,
        "kernel downgraded",
    ),
    (
        "W_CROSSCHECK_MISMATCH",
        0,
        "inspect the model; report it if it is valid",
        "B-rep and mesh results disagree",
        True,
        "kernels disagree",
    ),
    ("W_NONDETERMINISTIC", 0, "pin the tool version and settings", "repeated runs differ", False, None),
    (
        "W_CACHED_NONDETERMINISTIC",
        0,
        "pass cache=false for a fresh run",
        "cached result of a nondeterministic op",
        True,
        "cached, nondeterministic",
    ),
    ("W_LOW_RESOLUTION", 0, "raise max_tris or simplify the model", "resolution was coarsened", True, "low resolution"),
    ("W_ESTIMATE", 0, "use a more exact method when one exists", "the value is an estimate", True, "estimate"),
    ("W_NOT_SOLID", 0, "repair it with mesh.repair", "not a closed manifold", True, "not a closed solid"),
    (
        "W_BODIES_FAULTY",
        0,
        "compare the bodies named in msg with the source of the file, or export it again",
        "bodies are inside out, there twice, overlap or lie in each other",
        True,
        "faulty bodies",
    ),
    (
        "W_ATTRIBUTES_LOST",
        0,
        "avoid the voxel repair fallback",
        "UVs, colours or materials dropped",
        True,
        "attributes lost",
    ),
    (
        "W_VERSION_RACE",
        0,
        "compare the versions named in msg; a retry patch pins the version that was read",
        "the model name moved meanwhile, or an older version was named: later changes are not in the result",
        True,
        "version moved",
    ),
    (
        "W_FILE_SHADOWED",
        0,
        "pass the full path of the file you mean",
        "a relative name means two files, seen from the project folder and from the current directory",
        True,
        None,
    ),
    ("W_JOB_NOT_DETACHED", 0, "keep the parent running until the job ends", "job ends with its parent", False, None),
    (
        "W_FOLDER_CHANGED",
        0,
        "re-check model names, refs and note ids in this workspace",
        "the user changed the viewer project",
        True,
        "workspace changed",
    ),
    (
        "W_FOLDER_ASSUMED",
        0,
        "name the folder: --ws DIR, workspace=DIR, cad_session or CADFORAI_WORKSPACE",
        "no usable folder was named: the viewer's project, a new one or the default is used",
        True,
        None,
    ),
    (
        "W_VIEWER_CLOSED",
        0,
        "ask the user to open the viewer to watch, or name another folder",
        "nobody named a folder and the viewer is closed: its last project is used",
        True,
        None,
    ),
    (
        "W_FOLDER_RESTRICTED",
        0,
        "ask the user to press Trust this folder in the CAD_For_AI viewer",
        "an untrusted folder's plugins or settings were ignored",
        False,
        None,
    ),
    ("W_PLUGIN_SHADOWED", 0, "rename the plugin op to x.<plugin>.<op>", "plugin op shadows a built-in", False, None),
    ("W_DEPRECATED", 0, "use the replacement named in msg", "deprecated op or parameter", False, None),
    ("W_NONFINITE", 0, "check the inputs of the metric", "NaN or infinite values written as null", False, None),
)

for _code, _exit, _fix, _doc, _critical, _marker in _CORE_CODES:
    register_error(_code, exit=_exit, fix=_fix, doc=_doc, critical=_critical, marker=_marker)
del _code, _exit, _fix, _doc, _critical, _marker

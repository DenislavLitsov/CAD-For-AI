"""model.script, parent side (section 8.15): runs a design script in a child process through core.tools.run_tool
(an isolated work folder, the call's timeout killing the process tree with E_TIMEOUT, output captured to the call's
log), then names, tags and assembles what it returned.

- Inline `source` is stored as .cadforai/scripts/<sha256>.py and runs like a file.
- The workspace modules a script imports (an AST scan of import statements, followed through the modules it finds
  in the script's folder or the workspace root) are recorded as dependencies of the call, so editing one turns a
  cache hit into a miss.
- B-rep parts: tagged faces keep "<part>.<tag>"; the others inherit the names of the previous version of the same
  output by fingerprint re-matching (section 2.6, confidence >= 0.9), and new faces get "<part>.face[<k>]" with an
  unused k. A moved hole keeps its name.
- Several parts become an assembly (models.out) whose part tags are qualified ("base/base.rim") and whose intents
  read bare part names as "<part>/all"; one part is models.out itself.
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.tools import ToolAdapter, ToolRun

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx

__all__ = ["ScriptRunner", "imported_modules", "name_brep", "run_script", "script_intents"]


class ScriptRunner(ToolAdapter):
    """Runs cad_for_ai.pipeline.script_worker with this interpreter (never registered as a user tool)."""

    name = "design_script"

    def find(self, settings: Any) -> Path | None:
        return Path(sys.executable)

    def version(self, exe: Path) -> str:
        return ".".join(str(v) for v in sys.version_info[:3])

    def argv(self, job: Any, workdir: Path) -> list[str]:
        out = workdir / "parts"
        out.mkdir(parents=True, exist_ok=True)
        data = dict(job)
        data["out"] = str(out)
        (workdir / "job.json").write_text(json.dumps(data, ensure_ascii=True), encoding="utf-8")
        return ["-m", "cad_for_ai.pipeline.script_worker", str(workdir / "job.json")]

    def collect(self, run: ToolRun, job: Any) -> Mapping[str, Any]:
        path = run.workdir / "result.json"
        if not path.is_file():
            self.fail(run, "the design script process wrote no result", code="E_TOOL_NO_OUTPUT")
        result = json.loads(path.read_text(encoding="utf-8"))
        result["_parts_dir"] = str(run.workdir / "parts")
        result["_log"] = str(run.log)
        return result


def imported_modules(script: Path, search: Sequence[Path], limit: int = 64) -> list[Path]:
    """Workspace modules (files in `search` folders) imported by the script, followed transitively."""
    found: list[Path] = []
    todo = [script]
    seen: set[Path] = set()
    while todo and len(found) < limit:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        try:
            tree = ast.parse(path.read_bytes())
        except (OSError, SyntaxError, ValueError):
            continue
        names: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names += [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names.append(node.module)
        for name in names:
            parts = name.split(".")
            for base in search:
                candidates = [base.joinpath(*parts).with_suffix(".py"), base.joinpath(*parts, "__init__.py")]
                for cand in candidates:
                    if cand.is_file() and cand not in seen:
                        found.append(cand)
                        todo.append(cand)
                        break
    return sorted(set(found))


def _face_key(name: str, part: str) -> int | None:
    prefix = f"{part}.face["
    if name.startswith(prefix) and name.endswith("]"):
        inner = name[len(prefix) : -1]
        return int(inner) if inner.isdigit() else None
    return None


def name_brep(model: Any, prev: Any, part: str) -> tuple[Any, int, int]:
    """(renamed model, names rebound, names not rebound) of a script's B-rep part against its previous version."""
    from cad_for_ai.kernel.names import Name, NameTable, rematch

    n = len(model.faces())
    current = {i: str(model.names.name(i) or f"{part}.face[{i}]") for i in range(n)}
    tagged = {i: nm for i, nm in current.items() if _face_key(nm, part) is None}
    if prev is None or getattr(prev, "kind", None) != "brep":
        return model, 0, 0
    tag_roles = {Name.parse(nm).role for nm in tagged.values()}
    old = []
    for fid in range(len(prev.faces())):
        nm = prev.names.name(fid)
        if nm is None:
            continue
        parsed = Name.parse(nm)
        if parsed.feature != part or parsed.role in tag_roles:
            continue
        old.append((nm, prev.face_props(fid).fingerprint()))
    new = [(i, model.face_props(i).fingerprint()) for i in range(n) if i not in tagged]
    lo, hi = model.bbox()
    size = math.dist(lo, hi) or 1.0
    matched = rematch(old, new, size_mm=size) if old and new else {}
    names: dict[int, str] = dict(tagged)
    for nm, (ids, _conf) in matched.items():
        for j in ids:
            if j not in names:
                names[j] = nm if len(ids) == 1 else str(Name.parse(nm).base)
    used = {k for nm in names.values() if (k := _face_key(str(Name.parse(nm).base), part)) is not None}
    used |= {
        k for fid in range(len(prev.faces())) if (k := _face_key(str(prev.names.name(fid) or ""), part)) is not None
    }
    next_k = max(used, default=-1) + 1
    for i in range(n):
        if i not in names:
            names[i] = f"{part}.face[{next_k}]"
            next_k += 1
    renamed = model.evolve(names=NameTable(names))
    return renamed, len(matched), max(0, len(old) - len(matched))


def _normal_target(target: str, parts: Sequence[str], single: bool) -> str:
    """A script intent target as a selector on the output: a part name -> "<part>/all" (assembly) or "all" (one
    part); "<part>.<role>" names on an assembly -> "<part>/<part>.<role>"."""
    text = str(target)
    if single:
        return "all" if text in parts else text
    if text in parts:
        return f"{text}/all"
    head = text.split(".", 1)[0]
    if "/" not in text and "::" not in text and head in parts and "." in text:
        return f"{head}/{text}"
    return text


def script_intents(
    records: Sequence[Mapping[str, Any]], parts: Sequence[str], single: bool, source: str
) -> tuple[Any, ...]:
    """Intent objects of the recorded intents (ids "<kind>_<n>"), validated against their kinds."""
    from cad_for_ai.kernel.model import Intent, check_intent

    out: list[Any] = []
    counts: dict[str, int] = {}
    for rec in records:
        kind = str(rec.get("kind"))
        counts[kind] = counts.get(kind, 0) + 1
        iid = str(rec.get("id") or f"{kind}_{counts[kind]}")
        targets = tuple(_normal_target(t, parts, single) for t in rec.get("targets") or ())
        intent = Intent(
            id=iid,
            kind=kind,
            targets=targets,
            params=dict(rec.get("params") or {}),
            why=str(rec.get("why") or ""),
            source=source,
        )
        problems = check_intent(intent)
        if problems:
            raise CadError(
                "E_PARAM_RANGE",
                "design script intent: " + "; ".join(problems),
                "fix the intent(...) call of the script (cadforai describe model.intent lists the kinds)",
            )
        from cad_for_ai.lib.intent.compile import missing_params

        lacking = missing_params(kind, intent.params)
        if lacking:
            raise CadError(
                "E_PARAM_MISSING",
                f"design script intent {iid} ({kind}) needs {', '.join(lacking)}",
                "pass them to the intent(...) call of the script",
            )
        out.append(intent)
    return tuple(out)


def run_script(ctx: Ctx, script: Path, params: Mapping[str, Any], entry: str, single: str) -> Mapping[str, Any]:
    """Run the script in a child process within the call's remaining time; returns the worker's result record
    (raises the script's CadError, E_TIMEOUT when it runs out of time)."""
    from cad_for_ai.core.tools import run_tool

    job = {
        "script": str(script),
        "entry": entry,
        "params": dict(params),
        "root": str(ctx.workspace.root),
        "single": single,
    }
    remaining = ctx.remaining_s()
    timeout = remaining if remaining is not None else 600.0
    result, _run = run_tool(ScriptRunner(), job, ctx=ctx, timeout_s=max(0.001, timeout))
    error = result.get("error") if isinstance(result, Mapping) else None
    if error:
        raise CadError(
            str(error.get("code") or "E_TOOL_FAILED"),
            str(error.get("msg") or "the design script failed"),
            str(error.get("fix") or "fix the script"),
            param=error.get("param"),
            did_you_mean=error.get("did_you_mean") or (),
            allowed=error.get("allowed"),
            log=_log_ref(ctx, result.get("_log")),
        )
    return result


def _log_ref(ctx: Ctx, path: Any) -> str | None:
    if not path:
        return None
    try:
        return str(ctx.workspace.rel(path))
    except Exception:  # noqa: BLE001 - outside the workspace: the absolute path
        return str(path).replace("\\", "/")


def params_hash(params: Mapping[str, Any]) -> str:
    """sha256 of the canonical JSON of the params (provenance)."""
    text = json.dumps(dict(params), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

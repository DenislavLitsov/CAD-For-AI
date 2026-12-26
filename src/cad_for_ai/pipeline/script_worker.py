"""The child process of model.script: `python -m cad_for_ai.pipeline.script_worker <job.json>`.

It runs in the workspace root (cwd) with the script's folder and the root on sys.path, loads the script, checks the
params against @design (unit strings converted, bounds, unknown names), calls the entry function inside
cad_for_ai.script.recording(), converts every part to a kernel model and saves it into the job's output folder:
B-rep faces are named "<part>.<tag>" when tagged and "<part>.face[<k>]" otherwise (model.script re-matches them
against the previous version), manifolds keep the names of `label`, trimesh meshes become meshes or surfaces.
result.json holds the parts, tags, intents and what the script read (script_reads), or {"error": {...}} (the script's
own exceptions are E_TOOL_FAILED naming the line; the traceback goes to the tool log).
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import linecache
import os
import re
import sys
import traceback
from collections.abc import Iterator, Mapping
from importlib.machinery import ModuleSpec, PathFinder, SourceFileLoader
from pathlib import Path
from types import CodeType
from typing import Any

from cad_for_ai.pipeline.script_reads import ScriptReads

__all__ = ["main"]

_PART_RE = re.compile(r"^[a-z][a-z0-9_]*$")


class _ScriptError(Exception):
    def __init__(self, code: str, msg: str, fix: str, **extra: Any) -> None:
        super().__init__(msg)
        self.record = {"code": code, "msg": msg, "fix": fix, **{k: v for k, v in extra.items() if v is not None}}


class _DesignSourceLoader(SourceFileLoader):
    """Compile the source that the CAD cache tracks, even after a same-size edit in the same second. `source` is where
    the text lies when a check keeps the file elsewhere."""

    source: str | None = None

    def get_code(self, fullname: str) -> CodeType:
        filename = self.get_filename(fullname)
        return self.source_to_code(self.get_data(self.source or filename), filename)


def _use_design_sources(reads: ScriptReads) -> None:
    """Keep normal import resolution in this one-shot worker, bypassing bytecode only for design sources. `reads` notes
    what the design looks for, and observes the file readers of the CAD libraries as they are loaded."""

    class DesignPathFinder(PathFinder):
        @classmethod
        def find_spec(cls, fullname: str, path: Any = None, target: Any = None) -> ModuleSpec | None:
            spec = super().find_spec(fullname, path, target)
            reads.sought(fullname, path, spec.origin if spec is not None else None)
            if spec is not None and isinstance(spec.loader, SourceFileLoader) and reads.is_own(spec.loader.path):
                spec.loader = _DesignSourceLoader(fullname, spec.loader.path)
            if spec is not None and spec.loader is not None:
                reads.observe(fullname, spec.loader)
            return spec

    sys.meta_path[sys.meta_path.index(PathFinder)] = DesignPathFinder


def _load_module(path: Path, source: str) -> Any:
    spec = importlib.util.spec_from_file_location("cadforai_design_script", path)
    if spec is None or spec.loader is None:
        raise _ScriptError("E_MODEL_LOAD", f"cannot load {path.name} as a Python module", "pass a .py file")
    if isinstance(spec.loader, SourceFileLoader):
        spec.loader = _DesignSourceLoader(spec.name, str(path))
        spec.loader.source = source
        if source != str(path):  # else a warning would look for its line in the file of that name
            linecache.cache[str(path)] = (0, None, linecache.getlines(source), str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules["cadforai_design_script"] = module
    spec.loader.exec_module(module)
    return module


def _coerce_params(fn: Any, given: Mapping[str, Any], notes: list[str] | None = None) -> dict[str, Any]:
    """The entry function's params: unknown names refused, unit strings converted (each conversion appended to
    `notes` as "params.<name>: <text> -> <value>"), bounds checked."""
    import difflib
    import inspect

    meta = getattr(fn, "__cadforai_design__", None) or {}
    specs = dict(meta.get("params") or {})
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        sig = None
    accepts_any = sig is not None and any(p.kind is p.VAR_KEYWORD for p in sig.parameters.values())
    known = list(specs) or ([n for n in sig.parameters] if sig is not None else [])
    out: dict[str, Any] = {}
    for name, value in given.items():
        if name not in known and not accepts_any:
            close = difflib.get_close_matches(name, known, n=3, cutoff=0.6)
            raise _ScriptError(
                "E_PARAM_UNKNOWN",
                f"the design script has no param {name!r}",
                f"rename to {close[0]}" if close else "use the params of the script's @design",
                param=f"params.{name}",
                did_you_mean=close or None,
                allowed=None if close else known,
            )
        out[name] = value
    for name, p in specs.items():
        value = out.get(name, p.default)
        if p.unit:
            from cad_for_ai.core.errors import CadError
            from cad_for_ai.core.units import convert, registered_unit

            if (
                registered_unit(p.unit) is not None
                and isinstance(value, (int, float, str))
                and not isinstance(value, bool)
            ):
                try:
                    value, note = convert(value, p.unit)
                    if note and notes is not None:
                        notes.append(f"params.{name}: {note}")
                except CadError as err:
                    raise _ScriptError(err.code, f"params.{name}: {err.msg}", err.fix or "", param=f"params.{name}")
        elif isinstance(p.default, bool) and not isinstance(value, bool):
            raise _ScriptError("E_PARAM_TYPE", f"params.{name}: expected true or false", "pass a boolean")
        elif (
            isinstance(p.default, int)
            and not isinstance(p.default, bool)
            and isinstance(value, float)
            and value.is_integer()
        ):
            value = int(value)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if p.ge is not None and value < p.ge:
                raise _ScriptError(
                    "E_PARAM_RANGE",
                    f"params.{name} = {value} is below {p.ge}",
                    f"pass {name} >= {p.ge}",
                    param=f"params.{name}",
                    allowed=[p.ge, p.le],
                )
            if p.le is not None and value > p.le:
                raise _ScriptError(
                    "E_PARAM_RANGE",
                    f"params.{name} = {value} is above {p.le}",
                    f"pass {name} <= {p.le}",
                    param=f"params.{name}",
                    allowed=[p.ge, p.le],
                )
        out[name] = value
    return out


def _parts(result: Any, single: str) -> dict[str, Any]:
    if isinstance(result, Mapping):
        parts = {str(k): v for k, v in result.items()}
    elif isinstance(result, (list, tuple)):
        parts = {f"part{i}": v for i, v in enumerate(result)}
    elif result is None:
        raise _ScriptError("E_GEOM_EMPTY", "the entry function returned None", "return a shape or a dict of parts")
    else:
        parts = {single: result}
    if not parts:
        raise _ScriptError("E_GEOM_EMPTY", "the entry function returned no parts", "return a shape or a dict of parts")
    for name in parts:
        if not _PART_RE.match(name) or name == "out":
            raise _ScriptError(
                "E_PARAM_TYPE",
                f"part name {name!r} must match [a-z][a-z0-9_]* and not be 'out'",
                "rename the key of the returned dict",
            )
    return parts


def _faces_of(obj: Any) -> list[Any]:
    """TopoDS faces of a build123d / CadQuery object (a Face, a ShapeList, a Shape: its faces)."""
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS_Shape

    items = list(obj) if isinstance(obj, (list, tuple)) or type(obj).__name__ == "ShapeList" else [obj]
    out = []
    for item in items:
        shape = getattr(item, "wrapped", item)
        if not isinstance(shape, TopoDS_Shape):
            continue
        if shape.ShapeType() == TopAbs_FACE:
            out.append(shape)
            continue
        exp = TopExp_Explorer(shape, TopAbs_FACE)
        while exp.More():
            out.append(exp.Current())
            exp.Next()
    return out


def _edges_of(obj: Any) -> list[Any]:
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS_Shape

    items = list(obj) if isinstance(obj, (list, tuple)) or type(obj).__name__ == "ShapeList" else [obj]
    out = []
    for item in items:
        shape = getattr(item, "wrapped", item)
        if isinstance(shape, TopoDS_Shape) and shape.ShapeType() == TopAbs_EDGE:
            out.append(shape)
    return out


def _is_shape(obj: Any) -> bool:
    try:
        from cad_for_ai.kernel.brep import unwrap_shape

        unwrap_shape(obj)
        return True
    except Exception:  # noqa: BLE001 - not a B-rep shape (or OCP missing)
        return False


def _brep(obj: Any, part: str, tags: list[tuple[str, Any]]) -> tuple[Any, dict[str, str]]:
    from cad_for_ai.kernel.brep import BrepModel

    face_tags: list[tuple[str, list[Any]]] = []
    edge_tags: list[tuple[str, list[Any]]] = []
    for name, target in tags:
        if isinstance(target, str) or type(target).__module__.split(".")[0] == "manifold3d":
            continue
        faces = _faces_of(target)
        if faces:
            face_tags.append((name, faces))
            continue
        edges = _edges_of(target)
        if edges:
            edge_tags.append((name, edges))

    def roles(i: int, face: Any, origin: Any) -> tuple[str, str | None]:
        for name, faces in face_tags:
            if any(face.IsSame(f) for f in faces):
                return name, None
        return "face", str(i)

    model = BrepModel.from_shape(obj, feature=part, roles=roles)
    out: dict[str, str] = {}
    present = {name for name, faces in face_tags}
    for name in sorted(present):
        if any(str(model.names.name(i) or "").startswith(f"{part}.{name}") for i in range(len(model.faces()))):
            out[name] = f"{part}.{name}"
    for name, edges in edge_tags:
        names = []
        for i, e in enumerate(model.edges()):
            if any(e.IsSame(x) for x in edges):
                text = model.edge_name(i)
                if text:
                    names.append(text)
        if names:
            out[name] = "+".join(sorted(set(names)))
    return model, out


def _mesh(obj: Any, part: str, labels: Mapping[int, str], tags: list[tuple[str, Any]]) -> tuple[Any, dict[str, str]]:
    import numpy as np

    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable

    model = MeshModel.from_manifold(obj, feature=part, names=NameTable(dict(labels)), roles_by_normal=True)
    out: dict[str, str] = {}
    present = set(model.names.names())
    for name, target in tags:
        if type(target).__module__.split(".")[0] != "manifold3d":
            continue
        ids = {int(x) for x in np.unique(np.asarray(target.to_mesh64().face_id))}
        names = sorted({labels[i] for i in ids if i in labels and labels[i] in present})
        if names:
            out[name] = "+".join(names)
    return model, out


def _trimesh(obj: Any, part: str) -> Any:
    import numpy as np

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable
    from cad_for_ai.kernel.surface import SurfaceModel

    verts = np.asarray(obj.vertices, dtype=np.float64).reshape(-1, 3)
    tris = np.asarray(obj.faces, dtype=np.int64).reshape(-1, 3)
    try:
        mesh = MeshModel.from_arrays(verts, tris, feature=part)
    except CadError as err:
        if err.code != "E_MODEL_INVALID":
            raise
        labels = np.ones(len(tris), dtype=np.uint32)
        return SurfaceModel(verts=verts, tris=tris, labels=labels, names=NameTable({1: f"{part}.surface"}))
    return MeshModel.from_manifold(mesh.manifold, feature=part, names=mesh.names, roles_by_normal=True)


def _convert(obj: Any, part: str, rec: Any) -> tuple[Any, dict[str, str]]:
    from cad_for_ai.kernel.model import Model

    if isinstance(obj, Model):
        return obj, {}
    module = type(obj).__module__.split(".")[0]
    if module == "manifold3d":
        return _mesh(obj, part, rec.labels, rec.tags)
    if module == "trimesh" and hasattr(obj, "vertices") and hasattr(obj, "faces"):
        return _trimesh(obj, part), {}
    if _is_shape(obj):
        return _brep(obj, part, rec.tags)
    raise _ScriptError(
        "E_PARAM_TYPE",
        f"part {part!r} is a {type(obj).__name__}, which model.script cannot convert",
        "return build123d or CadQuery shapes (.wrapped or .val().wrapped), manifold3d Manifolds or trimesh meshes",
    )


def _run(job: Mapping[str, Any]) -> dict[str, Any]:
    root = Path(job["root"])
    script = Path(job["script"])
    out_dir = Path(job["out"])
    os.chdir(root)
    for entry in (str(root), str(script.parent)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    reads = ScriptReads(root, script.parent, out_dir.parent)
    _use_design_sources(reads)
    with _defaults(job), _surroundings(job, reads), reads.watching():
        result = _build(job, script, out_dir)
    result["read"] = reads.report(script, dict(job.get("params") or {}), job["source"])
    return result


@contextlib.contextmanager
def _defaults(job: Mapping[str, Any]) -> Iterator[None]:
    """The default parameters of the caller's session and recipes, for the calls the script makes (as the workers of
    the pool get them: runner.worker.apply_context)."""
    layers = job.get("recipes") or ()
    if not layers and not job.get("session"):
        yield  # without the import of the runtime, which most scripts do not need
        return
    from cad_for_ai.core import execute

    execute.set_session(execute.session_state()[0], job.get("session") or {})
    with contextlib.ExitStack() as stack:
        for layer in layers:
            stack.enter_context(execute.pipeline_defaults(layer))
        yield


@contextlib.contextmanager
def _surroundings(job: Mapping[str, Any], reads: ScriptReads) -> Iterator[None]:
    """What a script inside a check or a recipe has to know for the calls it makes itself (as `_defaults`): the calls it
    is a part of, and the names that only the check or the op around it sees. A script that has caught the refusal of a
    file is refused at its end (core.check_files)."""
    if not job.get("names") and not job.get("around"):
        yield
        return
    from cad_for_ai.core import check_files
    from cad_for_ai.core.execute import inside, judged, take_names
    from cad_for_ai.core.reads import recording as record_into
    from cad_for_ai.core.workspace import Workspace, copies_from, with_names

    with with_names(job.get("names") or {}, copies_from(job.get("copies"))), inside(job.get("around") or ()):
        ws = Workspace.find(explicit=reads.root)
        if not judged() or ws.private is None:
            yield
            return
        reads.check = ws
        check_files.own_begins(ws)
        try:
            yield
            with record_into(reads.deps):
                take_names(ws, check_files.made_beside(ws))
        finally:
            check_files.stop_if_refused(reads.deps)


def _build(job: Mapping[str, Any], script: Path, out_dir: Path) -> dict[str, Any]:
    """Load the script, call its entry function and save the parts it returns."""
    from cad_for_ai.script import recording

    module = _load_module(script, job["source"])
    entry_name = str(job.get("entry") or "build")
    fn = getattr(module, entry_name, None)
    if not callable(fn):
        import inspect

        functions = sorted(n for n, v in vars(module).items() if inspect.isfunction(v) and not n.startswith("_"))
        raise _ScriptError(
            "E_PARAM_RANGE",
            f"the script defines no function {entry_name!r}",
            "pass entry= naming one of the functions in allowed",
            param="entry",
            allowed=functions[:20],
        )
    notes: list[str] = []
    params = _coerce_params(fn, dict(job.get("params") or {}), notes)
    meta = getattr(fn, "__cadforai_design__", None) or {}
    with recording() as rec:
        rec.intents.extend(dict(i) for i in meta.get("intents") or ())
        result = fn(**params)
        parts = _parts(result, str(job.get("single") or "main"))
        records = []
        tags: dict[str, dict[str, str]] = {}
        for name, obj in parts.items():
            model, part_tags = _convert(obj, name, rec)
            stem = out_dir / name
            model.save(stem)
            records.append({"name": name, "kind": model.kind, "stem": name})
            tags[name] = part_tags
        selector_tags = {n: t for n, t in rec.tags if isinstance(t, str)}
    return {
        "parts": records,
        "tags": tags,
        "selector_tags": selector_tags,
        "intents": rec.intents,
        "params": {k: v for k, v in params.items() if isinstance(v, (int, float, str, bool))},
        "converted": notes,
    }


def _script_frame(exc: BaseException, script: Path) -> str:
    for frame in reversed(traceback.extract_tb(exc.__traceback__)):
        if Path(frame.filename).name == script.name:
            return f" (line {frame.lineno})"
    return ""


def main(argv: list[str] | None = None) -> int:
    """Run the job named by argv[0]; always writes result.json next to it."""
    args = list(sys.argv[1:] if argv is None else argv)
    job_path = Path(args[0])
    job = json.loads(job_path.read_text(encoding="utf-8"))
    out = job_path.parent / "result.json"
    try:
        result = _run(job)
    except _ScriptError as err:
        result = {"error": err.record}
    except BaseException as exc:  # noqa: BLE001 - the script's own failure is reported as a result
        traceback.print_exc()
        from cad_for_ai.core.errors import CadError

        missing = (exc.name or str(exc)) if isinstance(exc, ImportError) else ""
        if isinstance(exc, CadError):
            result = {"error": {"code": exc.code, "msg": exc.msg, "fix": exc.fix or "see the tool log"}}
        elif missing and missing.split(".")[0] != "cad_for_ai":  # a wrong name from the toolkit is a script error
            result = {
                "error": {
                    "code": "E_DEP_MISSING",
                    "msg": f"the design script imports {missing}, which is not installed",
                    "fix": f"install {missing} in the environment of cad-for-ai",
                }
            }
        else:
            where = _script_frame(exc, Path(job.get("script", "")))
            result = {
                "error": {
                    "code": "E_TOOL_FAILED",
                    "msg": f"the design script raised {type(exc).__name__}: {exc}{where}"[:300],
                    "fix": "fix the script; the traceback is in the log named in log",
                }
            }
    out.write_text(json.dumps(result, ensure_ascii=True, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

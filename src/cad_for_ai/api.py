"""The Python API (section 4.1): call, session, the ops proxy, load, save and show.

Module-level imports are standard library only, because `import cad_for_ai` binds `cad_for_ai.ops` to the proxy
defined here. Use the attribute for calls (cad.ops.measure.mass(model=...)); reach the op package `cad_for_ai.ops`
through importlib or `from cad_for_ai.ops.<ns> import <module>`, never `import cad_for_ai.ops.<ns>.<module> as x`.

call runs execute's dispatch (section 4.4 step 7): in-process, or in a pool worker with parallel=True and for ops of
cost "heavy" (whose Envelope.result then has no Result.raw; cad_for_ai.testing.call always runs in-process). save
stores models of the kernel and foreign objects (manifold3d, trimesh, build123d, CadQuery, OCP shapes) as named
workspace versions; show drills into results, jobs, models and the workspace.
"""

from __future__ import annotations

import inspect
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from cad_for_ai.core.result import Envelope
    from cad_for_ai.core.types import Detail
    from cad_for_ai.kernel.model import Model

__all__ = ["OpsProxy", "Session", "call", "load", "ops", "save", "session", "show"]

# Call options that may also be passed among the params (they are reserved names, so no op declares them).
_OPTION_PARAMS = ("budget_tokens", "job", "crosscheck", "workspace")


def call(
    op: str,
    /,
    *,
    detail: Detail = "normal",
    fields: Sequence[str] = (),
    since: str | None = None,
    cache: bool = True,
    timeout_s: float | None = None,
    parallel: bool = False,
    **params: Any,
) -> Envelope:
    """Run one op in-process (parallel=True: in a pool worker; ops of cost "heavy" also go to a worker, section 4.4
    step 7). Never raises CadError: ok=False envelopes carry it. The option names here and in CallOptions are
    reserved (4.3), so an op parameter can never collide with them."""
    from cad_for_ai.core.execute import CallOptions, execute

    extra = {name: params.pop(name) for name in _OPTION_PARAMS if name in params}
    workspace = extra.get("workspace")
    opts = CallOptions(
        detail=detail,
        fields=tuple(fields) if not isinstance(fields, str) else tuple(f for f in fields.split(",") if f),
        since=since,
        budget_tokens=extra.get("budget_tokens"),
        cache=cache,
        timeout_s=timeout_s,
        parallel=parallel,
        job=bool(extra.get("job", False)),
        crosscheck=bool(extra.get("crosscheck", False)),
        workspace=Path(workspace) if workspace not in (None, "") else None,  # "": a variable that is not set
    )
    return execute(op, params, opts)


@dataclass(frozen=True)
class Session:
    """The workspace and default parameters later calls use (layer 5 of section 4.13)."""

    workspace: Path
    defaults: Mapping[str, Any]


def session(workspace: str | os.PathLike[str] | None = None, **defaults: Any) -> Session:
    """Set the workspace and default params for later calls (e.g. printer="printer:fdm_generic_0.4")."""
    from cad_for_ai.core.execute import set_session

    if workspace == "":  # a variable that is not set names no folder
        workspace = None
    if workspace is not None:
        root = Path(workspace).resolve()
    else:
        root = _discover_workspace()
    set_session(root if workspace is not None else None, defaults)
    return Session(workspace=root, defaults=MappingProxyType(dict(defaults)))


def _discover_workspace() -> Path:
    from cad_for_ai.core.workspace import Workspace

    return Workspace.find().root


class OpsProxy:
    """cad.ops.measure.mass(model="part.step") -> Envelope: attributes walk namespaces to op callables that carry the
    op's real signature and docstring (help(), tab completion); calls go through `call`."""

    def __init__(self, prefix: str = "") -> None:
        self._prefix = prefix

    def _entries(self) -> Mapping[str, Any]:
        from cad_for_ai.core.registry import active

        return active().manifest()

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        full = f"{self._prefix}.{name}" if self._prefix else name
        entries = self._entries()
        if full in entries and "." in full:
            return _op_callable(full)
        if any(key.startswith(full + ".") for key in entries):
            return OpsProxy(full)
        raise AttributeError(f"no op or namespace named {full!r} (list them with cadforai ops)")

    def __dir__(self) -> list[str]:
        """The namespaces of the registry (or the ops of this namespace)."""
        prefix = self._prefix + "." if self._prefix else ""
        names = set()
        for key in self._entries():
            if "@" in key or not key.startswith(prefix):
                continue
            rest = key[len(prefix) :]
            names.add(rest.split(".")[0])
        return sorted(names)

    def __repr__(self) -> str:
        return f"<cad_for_ai ops {self._prefix or '(namespaces)'}>"


_CALLABLES: dict[str, Any] = {}


def _op_callable(name: str) -> Any:
    from cad_for_ai.core.registry import active

    spec = active().get(name)
    cached = _CALLABLES.get(name)
    if cached is not None and cached.__wrapped_spec__ is spec:
        return cached

    def bound(**params: Any) -> Envelope:
        return call(name, **params)

    target = getattr(spec.func, "__cadforai_typed__", spec.func) or spec.func
    try:
        sig = inspect.signature(target)
        params = [
            p.replace(kind=inspect.Parameter.KEYWORD_ONLY)
            for i, p in enumerate(sig.parameters.values())
            if not (i == 0 and p.name == "ctx") and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)
        ]
    except (TypeError, ValueError):
        params = []
    options = [
        inspect.Parameter("detail", inspect.Parameter.KEYWORD_ONLY, default="normal", annotation="Detail"),
        inspect.Parameter("fields", inspect.Parameter.KEYWORD_ONLY, default=(), annotation="Sequence[str]"),
        inspect.Parameter("since", inspect.Parameter.KEYWORD_ONLY, default=None, annotation="str | None"),
        inspect.Parameter("cache", inspect.Parameter.KEYWORD_ONLY, default=True, annotation="bool"),
        inspect.Parameter("timeout_s", inspect.Parameter.KEYWORD_ONLY, default=None, annotation="float | None"),
        inspect.Parameter("parallel", inspect.Parameter.KEYWORD_ONLY, default=False, annotation="bool"),
    ]
    if spec.produces is not None:
        options += [
            inspect.Parameter("feature", inspect.Parameter.KEYWORD_ONLY, default=None, annotation="str | None"),
            inspect.Parameter("save_as", inspect.Parameter.KEYWORD_ONLY, default=None, annotation="str | None"),
        ]
    bound.__signature__ = inspect.Signature([*params, *options], return_annotation="Envelope")  # type: ignore[attr-defined]
    bound.__doc__ = spec.doc or spec.summary
    bound.__name__ = name.split(".")[-1]
    bound.__qualname__ = name
    bound.__wrapped_spec__ = spec  # type: ignore[attr-defined]
    _CALLABLES[name] = bound
    return bound


ops: OpsProxy = OpsProxy()


def load(ref: str) -> Model:
    """Load any model ref (section 4.9): fixtures, the produced models of this process's results, workspace names
    and versions, files and r:ID refs of the session's (or the discovered) workspace."""
    from cad_for_ai.core.imports import in_turn
    from cad_for_ai.core.refs import parse_model_ref

    parsed = parse_model_ref(ref)
    with in_turn():
        if parsed.kind == "fixture":
            from cad_for_ai.kernel.fixtures import get_fixture

            model, _ = get_fixture(parsed.value, **dict(parsed.params or {}))
            return model
        if parsed.kind == "result":
            from cad_for_ai.core import execute

            found = execute.result_model(f"r:{parsed.value}", parsed.path)
            if found is not None:
                return found
        return _workspace().load(ref)


def _session_workspace() -> Path | None:
    from cad_for_ai.core.execute import session_state

    workspace, _ = session_state()
    return workspace


def _workspace() -> Any:
    """The running call's workspace, else the session's, else the discovered one (4.11). load, save and show have no
    envelope: what one would say about a folder nobody named is issued as a Python warning."""
    from cad_for_ai.core.execute import CallOptions, folder_of
    from cad_for_ai.core.workspace import current

    running = current()
    if running is not None:
        return running
    ws, _, notes = folder_of(CallOptions(), reply=False)
    for note in notes:
        from cad_for_ai.kernel.guards import warn

        warn(note["code"], note["msg"])
    return ws


_WORD_RE = re.compile(r"[a-z][a-z0-9_]*")


def save(obj: Model | Any, name: str, *, feature: str | None = None, tags: Mapping[str, str] | None = None) -> str:
    """Store a Model, manifold3d.Manifold, trimesh.Trimesh, build123d Shape, or any object exposing a TopoDS_Shape as
    `.wrapped` or `.val().wrapped` (CadQuery Shape/Workplane from the same OCP build); returns "name@vN".

    Foreign objects become kernel models named by `feature` (default: the name with "-" as "_"): a Manifold a mesh
    whose box-like faces get top/bottom/side[+x].. roles, a closed trimesh a mesh (an open one a surface), a shape a
    B-rep with "<feature>.face~k" faces. `tags` (tag -> selector, 4.9) are stored with the model; saving the content
    of the latest version again returns that version."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.imports import in_turn

    if feature is not None and (not isinstance(feature, str) or not _WORD_RE.fullmatch(feature)):
        raise CadError(
            "E_PARAM_TYPE", f"feature {feature!r} must match [a-z][a-z0-9_]*", "use a lowercase id", param="feature"
        )
    word = feature or _feature_of(name)
    with in_turn():
        model = _as_model(obj, word)
        if tags:
            model = model.evolve(tags={**dict(model.tags), **_checked_tags(tags)})
        handle = _workspace().save(model, name, op="cad.save", result=None)
        _workspace()  # once more: the save may have made the start folder a project
    return str(handle)


def _feature_of(name: Any) -> str:
    text = re.sub(r"[^a-z0-9_]", "_", str(name).lower()) if isinstance(name, str) else ""
    return text if _WORD_RE.fullmatch(text) else "saved"


def _checked_tags(tags: Mapping[str, str]) -> dict[str, str]:
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.refs import parse_selector

    out: dict[str, str] = {}
    for tag, selector in dict(tags).items():
        if not isinstance(tag, str) or not _WORD_RE.fullmatch(tag):
            raise CadError("E_PARAM_TYPE", f"tag {tag!r} must match [a-z][a-z0-9_]*", "rename the tag", param="tags")
        if not isinstance(selector, str):
            raise CadError("E_PARAM_TYPE", f"tag {tag}: the selector must be a string", "pass a selector", param="tags")
        parse_selector(selector)  # E_REF_SYNTAX with the column
        out[tag] = selector
    return out


def _as_model(obj: Any, feature: str) -> Model:
    """A kernel Model for `obj` (section 4.1 save)."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.model import Model

    if isinstance(obj, Model):
        return obj
    module = type(obj).__module__ or ""
    if module.split(".")[0] == "manifold3d":
        from cad_for_ai.kernel.mesh import MeshModel

        return MeshModel.from_manifold(obj, feature=feature, roles_by_normal=True)
    if module.split(".")[0] == "trimesh" and hasattr(obj, "vertices") and hasattr(obj, "faces"):
        return _from_triangles(obj.vertices, obj.faces, feature)
    if module.split(".")[0] == "OCP" or hasattr(obj, "wrapped") or callable(getattr(obj, "val", None)):
        from cad_for_ai.kernel.brep import BrepModel

        return BrepModel.from_shape(obj, feature=feature)
    raise CadError(
        "E_PARAM_TYPE",
        f"cannot save a {type(obj).__name__}",
        "pass a Model, manifold3d.Manifold, trimesh.Trimesh, build123d Shape or an object with .wrapped",
        param="obj",
    )


def _from_triangles(vertices: Any, faces: Any, feature: str) -> Model:
    import numpy as np

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable
    from cad_for_ai.kernel.surface import SurfaceModel

    verts = np.asarray(vertices, dtype=np.float64).reshape(-1, 3)
    tris = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    try:
        mesh = MeshModel.from_arrays(verts, tris, feature=feature)
    except CadError as err:
        if err.code != "E_MODEL_INVALID":
            raise
        labels = np.ones(len(tris), dtype=np.uint32)
        return SurfaceModel(verts=verts, tris=tris, labels=labels, names=NameTable({1: f"{feature}.surface"}))
    return MeshModel.from_manifold(mesh.manifold, feature=feature, names=mesh.names, roles_by_normal=True)


def show(ref: str, path: str = "", page: int = 0) -> dict[str, Any]:
    """Drill into r:ID, j:ID, a model name or "ws" (the CLI's `show` and MCP cad_show answer the same).

    - r:ID [path]: the stored full-precision envelope, or the value at path ("data.min_mm"), in 4,000-character
      pages: {"ref", "path", "page", "pages", "text"}. Use numeric path components as zero-based
      indices into vectors and rows. A column can also be named ("checks.rows.0.value").
      Concatenate text before decoding JSON.
    - ws [path]: the workspace report (root, default, models, versions, results, cache_mb, jobs_running), paged
      the same way; a path picks one key.
    - j:ID: the job's status as a dict; path "result": the final envelope as a dict once the job has ended.
    - a model ref (bracket, bracket@v3): {"ref", "name", "version", "hash", "kind", "path"}; path "tags" or
      "intents" lists them; "info", "faces", "edges" or "history" returns the envelope of the op model.<path>.
    Unknown refs and paths raise CadError (E_REF_NOT_FOUND, E_PARAM_TYPE); a page out of range E_PARAM_RANGE."""
    from cad_for_ai.core import execute
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.imports import in_turn
    from cad_for_ai.core.render import dumps, stored_envelope

    if not isinstance(ref, str) or not ref.strip():
        raise CadError("E_REF_SYNTAX", "show needs a ref: r:ID, j:ID, a model name or ws", "pass a ref", param="ref")
    if ref.startswith("r:"):
        full = execute._load_result(ref.split(".")[0], execute.CallOptions())
        sub = path or (ref.split(".", 1)[1] if "." in ref else "")
        return _page(ref, sub, page, dumps(_drill(stored_envelope(full), sub, ref, "data.min_mm")))
    if ref.startswith("j:"):
        return _show_job(ref, path)
    ws = _workspace()
    if ref == "ws":
        return _page(ref, path, page, dumps(_drill(ws.info(), path, ref, "models")))
    with in_turn():
        return _show_model(ref, path, ws)


def _drill(node: Any, sub: str, ref: str, example: str) -> Any:
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.render import lookup_path

    found, value = lookup_path(node, sub)
    if not found:
        raise CadError(
            "E_REF_NOT_FOUND",
            f"{ref} has no path {sub!r}",
            f"use a path listed in allowed, e.g. {example}",
            param="path",
            allowed=sorted(value) if isinstance(value, Mapping) else None,
        )
    return value


def _page(ref: str, sub: str, page: int, text: str) -> dict[str, Any]:
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.render import PAGE_CHARS

    pages = max(1, -(-len(text) // PAGE_CHARS))
    if not isinstance(page, int) or isinstance(page, bool) or not 0 <= page < pages:
        raise CadError(
            "E_PARAM_RANGE",
            f"page {page} is out of range (0..{pages - 1})",
            "pass a page within allowed",
            param="page",
            allowed=[0, pages - 1],
        )
    return {
        "ref": ref,
        "path": sub,
        "page": page,
        "pages": pages,
        "text": text[page * PAGE_CHARS : (page + 1) * PAGE_CHARS],
    }


def _show_job(ref: str, path: str) -> dict[str, Any]:
    import dataclasses

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.runner import jobs

    root = _workspace().root
    if path == "result":
        answer = jobs.wait(ref, 0.0, workspace=root)
        if isinstance(answer, jobs.JobStatus):
            return dataclasses.asdict(answer)
        return answer.to_dict()  # type: ignore[no-any-return]
    if path:
        raise CadError(
            "E_PARAM_TYPE", f"a job has no path {path!r}", "use one of allowed", param="path", allowed=["result"]
        )
    return dataclasses.asdict(jobs.status(ref, workspace=root))


_MODEL_OPS = ("info", "faces", "edges", "history")


def _show_model(ref: str, path: str, ws: Any) -> dict[str, Any]:
    from cad_for_ai.core.errors import CadError

    if path in _MODEL_OPS:
        from cad_for_ai.core.execute import CallOptions, execute

        return execute(f"model.{path}", {"model": ref}, CallOptions(workspace=ws.root)).to_dict()
    handle = ws.resolve(ref)
    out: dict[str, Any] = {
        "ref": str(handle),
        "name": handle.name,
        "version": handle.version,
        "hash": handle.hash,
        "kind": handle.kind,
        "path": ws.rel(handle.path) if handle.path != Path() else None,
    }
    if not path:
        return out
    if path in ("tags", "intents"):
        model = ws.load(handle)
        if path == "tags":
            return {"ref": str(handle), "tags": dict(model.tags)}
        items = [i.to_dict() if hasattr(i, "to_dict") else str(i) for i in model.intents]
        return {"ref": str(handle), "intents": items}
    raise CadError(
        "E_PARAM_TYPE",
        f"a model has no path {path!r}",
        "use one of allowed",
        param="path",
        allowed=["tags", "intents", *_MODEL_OPS],
    )

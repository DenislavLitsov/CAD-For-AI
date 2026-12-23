"""`cadforai show REF [PATH] [--page N]` (section 5.1).

REF = r:ID | j:ID | model name | ws; full results are paged in 4,000-character pages.
- r:ID [PATH]: the stored full-precision envelope (or the value at PATH, e.g. data.min_mm), paged (cad.show).
- j:ID: the job's status; j:ID result: its final envelope once it has ended.
- ws: the workspace report (root, models, versions, results, cache_mb, jobs_running).
- a model ref (bracket, bracket@v3): its handle (name, version, hash, kind, path); PATH tags or intents lists them;
  PATH info, faces, edges or history runs the op model.<PATH> on it.
"""

from __future__ import annotations

import argparse
import dataclasses
from pathlib import Path
from typing import Any

__all__ = ["HELP", "NAME", "add_arguments", "run"]

NAME = "show"
HELP = "drill into a result, job, model or the workspace"
_MODEL_OPS = ("info", "faces", "edges", "history")


def add_arguments(p: argparse.ArgumentParser) -> None:
    """Add this command's arguments to its subparser."""
    from cad_for_ai.cli.args import add_common_flags

    p.add_argument("ref", help="r:ID, j:ID, a model name or ws")
    p.add_argument("path", nargs="?", default="", help="a path inside it, e.g. data.min_mm")
    p.add_argument("--page", type=int, default=0, help="page of a long answer (4,000 characters each)")
    add_common_flags(p)


def _page(ref: str, path: str, page: int, text: str) -> dict[str, Any]:
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.render import PAGE_CHARS

    pages = max(1, -(-len(text) // PAGE_CHARS))
    if not 0 <= page < pages:
        raise CadError(
            "E_PARAM_RANGE",
            f"page {page} is out of range (0..{pages - 1})",
            "pass a page within allowed",
            param="page",
            allowed=[0, pages - 1],
        )
    return {
        "ref": ref,
        "path": path,
        "page": page,
        "pages": pages,
        "text": text[page * PAGE_CHARS : (page + 1) * PAGE_CHARS],
    }


def _job(ref: str, path: str) -> tuple[dict[str, Any] | None, Any]:
    from cad_for_ai.runner import jobs

    if path == "result":
        answer = jobs.wait(ref, 0.0)
        if isinstance(answer, jobs.JobStatus):
            return dataclasses.asdict(answer), None
        return None, answer
    return dataclasses.asdict(jobs.status(ref)), None


def _model(ref: str, path: str, ws: Any) -> tuple[dict[str, Any] | None, Any]:
    from cad_for_ai.core.errors import CadError

    if path in _MODEL_OPS:
        from cad_for_ai.core.execute import CallOptions, execute

        return None, execute(f"model.{path}", {"model": ref}, CallOptions(workspace=ws.root))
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
        return out, None
    if path in ("tags", "intents"):
        model = ws.load(handle)
        value = getattr(model, path, None)
        if path == "intents":
            value = [dataclasses.asdict(i) if dataclasses.is_dataclass(i) else str(i) for i in value or ()]
        else:
            value = dict(value or {})
        return {"ref": str(handle), path: value}, None
    raise CadError(
        "E_PARAM_TYPE",
        f"a model has no path {path!r}",
        "use one of allowed",
        param="path",
        allowed=["tags", "intents", *_MODEL_OPS],
    )


def run(args: argparse.Namespace) -> int:
    """Run the command and return its exit code (section 5.1)."""
    from cad_for_ai.cli import say_folder, workspace_root
    from cad_for_ai.cli.format import dumps_line, error_envelope, exit_code, format_envelope, write_line
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.execute import set_session

    ref = str(args.ref)
    try:
        root = workspace_root(args.ws)
        if args.ws:
            set_session(root, {})
        data: dict[str, Any] | None
        if ref.startswith("r:"):
            from cad_for_ai.api import show

            data, env = show(ref, args.path, args.page), None
        elif ref.startswith("j:"):
            data, env = _job(ref, args.path)
        else:
            from cad_for_ai.core.workspace import Workspace

            ws = Workspace.find(explicit=root)
            if ref == "ws":
                data, env = _page("ws", args.path, args.page, dumps_line(ws.info())), None
            else:
                data, env = _model(ref, args.path, ws)
        say_folder(data if env is None else env, args.ws)
    except CadError as err:
        env = say_folder(error_envelope(f"show {ref}", err), args.ws)
        write_line(format_envelope(env))
        return exit_code(env)
    if env is not None:
        write_line(format_envelope(env))
        return exit_code(env)
    write_line(dumps_line(data))
    return 0

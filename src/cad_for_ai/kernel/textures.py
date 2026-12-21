"""Content-addressed texture images shared by import, asset and export operations."""

from __future__ import annotations

import contextlib
import hashlib
import re
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from cad_for_ai.kernel.model import atomic_write_bytes

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx


def _workspace(ctx):
    if ctx is None:
        return None
    try:
        return ctx.workspace
    except NotImplementedError:
        return None


_TEXTURES: dict[str, tuple[bytes, str]] = {}
_TEX_LOCK = threading.Lock()
_TEX_KEEP = 64


def store_texture(ctx: Ctx | None, data: bytes, ext: str) -> str:
    """Keep a texture image content-addressed and return its sha256 (Material.texture): in the call's workspace as
    .cadforai/objects/<hh>/<sha256>.<ext> (no meta record, so ws.gc never lists it), and in this process."""
    digest = hashlib.sha256(data).hexdigest()
    with _TEX_LOCK:
        _TEXTURES[digest] = (data, ext)
        while len(_TEXTURES) > _TEX_KEEP:
            _TEXTURES.pop(next(iter(_TEXTURES)))
    ws = _workspace(ctx)
    if ws is not None:
        with contextlib.suppress(OSError, NotImplementedError):
            target = Path(ws.state) / "objects" / digest[:2] / f"{digest}.{ext}"
            if not target.is_file():
                ws.ensure()
                atomic_write_bytes(target, data)
    return digest


def load_texture(ctx: Ctx | None, digest: str) -> tuple[bytes, str] | None:
    """(bytes, extension) of a stored texture, or None when neither this process nor the workspace has it."""
    with _TEX_LOCK:
        found = _TEXTURES.get(digest)
    if found is not None:
        return found
    ws = _workspace(ctx)
    if ws is None:
        from cad_for_ai.core.workspace import current

        ws = current()
    if ws is None or not re.fullmatch(r"[0-9a-f]{64}", str(digest)):
        return None
    folder = Path(ws.state) / "objects" / digest[:2]
    for candidate in sorted(folder.glob(f"{digest}.*")) if folder.is_dir() else ():
        if candidate.name.endswith(".meta.json"):
            continue
        with contextlib.suppress(OSError):
            return candidate.read_bytes(), candidate.suffix.lstrip(".")
    return None

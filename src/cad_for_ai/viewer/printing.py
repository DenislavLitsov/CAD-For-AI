"""Prepare full-resolution geometry for a viewer download or a local slicer."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from cad_for_ai import call
from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.asm import AsmModel
from cad_for_ai.kernel.model import Model
from cad_for_ai.viewer.worker import MAX_FILE


def _placed(model: Model, pose: dict, part: str | None) -> Model:
    """Freeze the actual pose, independent of camera, section, visibility and explode settings."""
    if not isinstance(model, AsmModel):
        if part is not None or pose:
            raise ValueError("Only assemblies accept a part or joint positions.")
        if model.kind not in ("mesh", "surface", "brep"):
            raise CadError("E_KERNEL_MISMATCH", "This model has no 3D faces.", "Choose a mesh, solid or assembly.")
        return model
    if part is not None and (not isinstance(part, str) or part not in model.parts):
        raise ValueError("Choose a part of the displayed assembly.")
    # Compute all placements first. A selected part may depend on several other
    # joints, including a coupling to a part left out of the exported geometry.
    placed = model.pose(pose)
    names = [part] if part is not None else sorted(model.parts)
    if not names:
        raise ValueError("Choose an assembly with at least one part.")
    # io.write sees a static assembly at its home positions. Attach exactly the
    # requested parts so the temporary workspace can resolve their geometry.
    return AsmModel(
        parts={name: model.parts[name] for name in names},
        placements={name: placed[name] for name in names},
    ).with_parts({name: model.part_model(name) for name in names})


def export_model(model: Model, args: dict, scratch: Path, output: Path) -> dict[str, Any]:
    """Write a printable file to a new engine-owned staging path.

    The route supplies both paths, never the browser. The CAD writer runs in the
    worker's scratch workspace, away from the user's files and revision history.
    STL contains the placed triangles. 3MF keeps the individual build objects.
    Neither format exports the CAD sidecar, joint definitions, tags or intents.
    """
    if not isinstance(args, dict) or set(args) - {"expected", "pose", "part", "format"}:
        raise ValueError("Choose a format, a displayed version and optional part and pose.")
    fmt = args.get("format")
    if fmt not in ("stl", "3mf") or output.suffix != "." + fmt:
        raise ValueError("Choose STL or 3MF.")
    if output.exists() or output.is_symlink():
        raise ValueError("The export destination is already in use.")
    identity = model.version_hash()
    if args.get("expected") != identity:
        raise CadError("E_VIEW_STALE_REV", "The model changed.", "Reload the model before exporting it.")
    pose = args.get("pose", {})
    if not isinstance(pose, dict):
        raise TypeError("Provide joint positions as an object.")
    geometry = _placed(model, pose, args.get("part"))
    name = "out/geometry." + fmt
    # File extensions alone do not override the engine's user-level format defaults.
    reply = call(
        "io.write",
        model=geometry,
        path=name,
        format=fmt,
        units="mm",
        binary=True,
        sheet="solid",
        sidecar=False,
        workspace=scratch,
        cache=False,
    )
    data = reply.unwrap().data
    path = scratch / name
    size = path.stat().st_size
    if size > MAX_FILE:
        raise CadError("E_TOO_LARGE", "The export exceeds 512 MiB.", "Export one component at a time.")
    if not data.get("tris") or not size:
        raise CadError("E_GEOM_EMPTY", "No printable faces were found.", "Choose another model.")
    with path.open("rb") as source, output.open("xb") as destination:
        shutil.copyfileobj(source, destination)
    return {
        "hash": identity,
        "format": fmt,
        "units": "mm",
        "bytes": size,
        "tris": data["tris"],
        **({"entities": data["entities"]} if fmt == "3mf" else {}),
        "warnings": [warning["code"] for warning in reply.warn],
    }

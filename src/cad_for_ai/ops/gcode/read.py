"""gcode.read: read an FDM G-code file (or inline G-code) into a toolpath model (section 8.13)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FileIn

if TYPE_CHECKING:
    import numpy as np

__all__ = ["read"]

_TESTS = "tests/ops/gcode/test_read.py::"
_SAMPLE = "; filament_diameter = 1.75\nM83\n;LAYER_CHANGE\nG1 Z0.2\n;TYPE:Outer wall\nG1 X10 E0.4 F1200\nG1 Y10 E0.4\n"


@op(
    "gcode.read",
    version="1.0.0",
    returns={
        "layers": Metric("count", "printed layers (layers with extrusions)", priority=0),
        "moves": Metric("count", "moves read (an arc counts once per chord)"),
        "extruded_mm3": Metric("mm3", "extruded volume after every flow multiplier (M221, filament area)", priority=0),
        "time_s": Metric("s", "print time: the slicer's estimate in the file, else the feed-rate time", priority=0),
        "slicer": Metric("str", "slicer named in the file (empty when none)"),
        "slicer_version": Metric("str", "its version"),
        "bounds_min_mm": Metric("mm", "min corner of the object's beads (edges, plate frame)", shape="vec3"),
        "bounds_max_mm": Metric("mm", "max corner of the object's beads (edges, plate frame)", shape="vec3"),
    },
    produces="toolpath",
    cost="slow",
    stability="stable",
    errors=("E_GCODE_PARSE", "E_REF_NOT_FOUND", "E_GEOM_EMPTY", "E_PARAM_MISSING", "E_PARAM_TYPE", "E_PARAM_RANGE"),
    keywords=("g-code", "gcode", "toolpath", "slicer output", "parse", "orcaslicer", "prusaslicer", "as printed"),
    validated_by=(
        _TESTS + "test_widths_from_volume_are_exact",
        _TESTS + "test_arc_lengths_exact_within_chord",
        _TESTS + "test_m82_and_m83_give_equal_volumes",
        _TESTS + "test_m221_scales_volumes",
        _TESTS + "test_recorded_orca_cube_has_100_layers",
        _TESTS + "test_plate_transform_and_inline_content",
        _TESTS + "test_bounds_are_bead_edges",
        _TESTS + "test_names_and_escaped_content",
    ),
    examples=[
        Example(
            {"content": _SAMPLE},
            expect={"layers": (1, 0), "extruded_mm3": (1.924226, 1e-6)},
            note="0.8 mm of 1.75 mm filament: 0.8 pi 0.875^2 = 1.924226 mm3 on one layer",
        )
    ],
    exclusive=[("path", "content")],
)
def read(
    ctx: Ctx,
    path: FileIn | None = None,
    flavor: Literal["auto", "marlin", "klipper", "reprap"] = "auto",
    plate_transform: list[list[float]] | None = None,
    content: str | None = None,
) -> Result:
    """Read FDM G-code into a toolpath model: moves, volumes, widths, layers.

    Args:
        path: the G-code file (.gcode, .gco; plain text).
        flavor: how G90/G91 treat E (auto: from the file).
        plate_transform: 4x4 model -> plate transform used to slice (turns about z only).
        content: inline G-code instead of a file (literal \\n splits lines).

    Notes:
        width_mm from volume: w = A/h + h(1 - pi/4). Saved as <stem>-toolpath; a .gcode path is a toolpath too.
    """
    from cad_for_ai.lib.gcode.parse import parse_text, read_gcode

    if path is None and content is None:
        raise CadError("E_PARAM_MISSING", "gcode.read needs path or content", "pass path=<file.gcode>", param="path")
    transform = _transform(plate_transform)
    if content is not None:
        text = _unescaped(content)
        parsed = parse_text(text, flavor=flavor, source="inline")
        source_name = None
    else:
        file = _resolve_path(ctx, str(path))
        parsed = read_gcode(file, flavor=flavor)
        source_name = file.name
    for code, msg in parsed.notes:
        ctx.warn(code, msg)
    if len(parsed.cols["kind"]) == 0:
        if content is not None:
            raise CadError(
                "E_GEOM_EMPTY",
                "the G-code content has no moves",
                "pass G-code with G0/G1 moves, one command per line",
                param="content",
            )
        raise CadError("E_GEOM_EMPTY", "the G-code has no moves", "read a G-code file made by a slicer", param="path")
    tp = parsed.toolpath(transform)
    lo, hi = _bead_bounds(tp)
    header = tp.header
    data: dict[str, Any] = {
        "layers": int(header["layers"]),
        "moves": len(tp),
        "extruded_mm3": float(header["filament_mm3"]),
        "time_s": float(header["time_s"]),
        "slicer": str(header.get("slicer") or ""),
        "slicer_version": str(header.get("version") or ""),
        "bounds_min_mm": lo,
        "bounds_max_mm": hi,
    }
    produced: Any = tp
    if ctx.save_as:
        produced = ctx.save(tp, "out", name=ctx.save_as)
    elif source_name and ctx.depth == 0:
        produced = ctx.save(tp, "out", name=_stem_name(source_name))
    who = f"{data['slicer']} {data['slicer_version']}".strip() or "unknown slicer"
    size = [h - low for low, h in zip(lo, hi)]
    n_obj = len(header.get("objects") or [])
    layers = data["layers"]
    summary = (
        f"{layers} layer{'' if layers == 1 else 's'}, {data['moves']} moves, {data['extruded_mm3']:.1f} mm3, "
        f"{_duration(data['time_s'])} ({who}); "
        + (f"{n_obj} objects, " if n_obj > 1 else "")
        + f"beads {size[0]:.2f} x {size[1]:.2f} x {size[2]:.2f} mm"
    )
    return Result(
        data=data,
        models={"out": produced},
        method="toolpath",
        accuracy={"abs_mm": 0.01, "rel": 1e-6},
        summary=summary[:160],
    )


def _unescaped(content: str) -> str:
    """Inline G-code as given, or split at literal \\n when it is one line holding them (a shell passed the escaped
    text of a describe example)."""
    if "\n" not in content and "\r" not in content and "\\n" in content:
        return content.replace("\\r\\n", "\n").replace("\\n", "\n")
    return content


def _bead_bounds(tp: Any) -> tuple[list[float], list[float]]:
    """Corners of the object's beads (plate frame): centre lines grown by w / 2 in x and y, z from the bottom of
    the lowest bead (nozzle height - layer height) to the highest nozzle height. Without object extrusions: the
    extent of every move."""
    import numpy as np

    from cad_for_ai.lib.gcode.beads import object_mask

    mask = object_mask(tp)
    c = tp.cols
    if not mask.any():
        (x0, y0, z0), (x1, y1, z1) = tp.bbox()
        return [x0, y0, z0], [x1, y1, z1]
    half = np.asarray(c["width_mm"], dtype=np.float64)[mask] / 2.0
    xs0 = np.minimum(c["x0_mm"][mask], c["x1_mm"][mask]) - half
    xs1 = np.maximum(c["x0_mm"][mask], c["x1_mm"][mask]) + half
    ys0 = np.minimum(c["y0_mm"][mask], c["y1_mm"][mask]) - half
    ys1 = np.maximum(c["y0_mm"][mask], c["y1_mm"][mask]) + half
    top = np.maximum(c["z0_mm"][mask], c["z1_mm"][mask])
    bottom = top - np.asarray(c["height_mm"], dtype=np.float64)[mask]
    lo = [float(xs0.min()), float(ys0.min()), float(bottom.min())]
    hi = [float(xs1.max()), float(ys1.max()), float(top.max())]
    return lo, hi


def _transform(value: Any) -> np.ndarray | None:
    import numpy as np

    from cad_for_ai.lib.gcode.beads import turns_about_z_only

    if value is None:
        return None
    try:
        m = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise CadError(
            "E_PARAM_TYPE",
            "plate_transform must be a 4x4 matrix of numbers",
            "pass 4 rows of 4",
            param="plate_transform",
        ) from exc
    if m.shape != (4, 4) or not np.all(np.isfinite(m)):
        raise CadError(
            "E_PARAM_TYPE",
            f"plate_transform must be a 4x4 matrix (got shape {list(m.shape)})",
            "pass 4 rows of 4 numbers (the model -> plate transform)",
            param="plate_transform",
        )
    if not turns_about_z_only(m):
        raise CadError(
            "E_PARAM_RANGE",
            "plate_transform tilts, mirrors or scales the model; the twin needs a placement on the bed: turns "
            "about z and shifts",
            "pass the model as placed (model.transform) to the twin ops and read the G-code without plate_transform",
            param="plate_transform",
        )
    return m


def _resolve_path(ctx: Ctx, path: str) -> Path:
    try:
        found = Path(ctx.workspace.file_path(path))
    except NotImplementedError:
        found = Path(path)
    if not found.is_file():
        raise CadError(
            "E_REF_NOT_FOUND",
            f"no file {Path(path).as_posix()}",
            "check the path (a relative path is looked up in the project folder, then in the current directory)",
            param="path",
        )
    return found


def _stem_name(file_name: str) -> str:
    """The workspace name of a read file: <stem>-toolpath, sanitised (4.11 <base>-<role>; the stem alone may name
    the mesh the G-code was sliced from)."""
    stem = Path(file_name).stem
    text = re.sub(r"[^a-z0-9_-]", "_", stem.lower()).strip("_-") or "gcode"
    if not text[0].isalpha():
        text = "g" + text
    return f"{text[:55]}-toolpath"


def _duration(seconds: float) -> str:
    s = round(seconds)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m {sec:02d}s"

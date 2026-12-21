"""Shaft hardware, rectangular seal glands and stock sections. All dimensions in mm."""

from __future__ import annotations

import math
import re
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.std.fasteners import positive
from cad_for_ai.lib.std.tables import size_row

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.mesh import MeshModel


def _standard(got: str, want: str) -> None:
    if re.sub(r"[\s_-]+", "", got).upper() != want:
        raise CadError(
            "E_PARAM_RANGE", f"unsupported standard {got!r}", f"use {want}", param="standard", allowed=[want]
        )


def _wrap(ctx: Ctx, part: Any, role: str) -> MeshModel:
    from cad_for_ai.kernel.mesh import MeshModel

    out = MeshModel.from_manifold(part, feature=ctx.feature, role=role, roles_by_normal=True)
    if out.bodies() != 1 or out.volume_mm3() <= 0:
        raise CadError("E_GEOM_OP_FAILED", "section does not make one solid", "check the selected hardware dimensions")
    return out


def key(ctx: Ctx, shaft: float, standard: str, length: float | None) -> tuple[MeshModel, dict[str, Any]]:
    import manifold3d as md

    _standard(standard, "DIN6885A")
    table = ctx.table("din6885a")
    if not isinstance(table, dict) or not table.get("rows") or not table.get("cols"):
        raise CadError("E_SCHEMA_INVALID", "invalid DIN 6885 table", "use cols and rows")
    matches = []
    for cells in table["rows"]:
        rec = dict(zip(table["cols"], cells))
        lo = positive(rec, "shaft_min_mm")
        if (lo < shaft or shaft == lo == 6) and shaft <= positive(rec, "shaft_max_mm"):
            matches.append(rec)
    if len(matches) != 1:
        raise CadError(
            "E_PARAM_RANGE",
            "no unique key size for the selected shaft",
            "check std.lookup din6885a for supported diameters",
            param="shaft_d_mm",
        )
    row = matches[0]
    b, h, t1, t2 = (positive(row, k) for k in ("b_mm", "h_mm", "t1_mm", "t2_mm"))
    length = positive(row, "length_mm") if length is None else float(length)
    if length < b:
        raise CadError(
            "E_PARAM_RANGE",
            "a rounded key must be at least one width long",
            f"choose length_mm >= {b:g}",
            param="length_mm",
        )
    cap = md.CrossSection.circle(b / 2, 128)
    half = (length - b) / 2
    footprint = (cap.translate((-half, 0)) + cap.translate((half, 0))).hull() if half else cap
    out = _wrap(ctx, footprint.extrude(h), "key")
    return out, {
        "b_mm": b,
        "h_mm": h,
        "t1_mm": t1,
        "t2_mm": t2,
        "length_mm": length,
        "volume_mm3": out.volume_mm3(),
        "source": row["source"],
    }


def pin(ctx: Ctx, standard: str, d: float, length: float) -> tuple[MeshModel, dict[str, Any]]:
    import manifold3d as md

    _standard(standard, "ISO2338")
    row = size_row(ctx, "iso2338", f"{d:g}", param="d_mm")
    bevel = positive(row, "chamfer_mm")
    r = d / 2
    end = r - bevel * math.tan(math.radians(15))
    if length <= 2 * bevel or end <= 0:
        raise CadError(
            "E_PARAM_RANGE", "end chamfers leave no cylindrical shank", "increase length_mm", param="length_mm"
        )
    # Revolving one profile retains a clean shank between the two chamfers.
    section = md.CrossSection([[(0, 0), (end, 0), (r, bevel), (r, length - bevel), (end, length), (0, length)]])
    out = _wrap(ctx, section.revolve(192), "pin")
    return out, {
        "volume_mm3": out.volume_mm3(),
        "chamfer_mm": bevel,
        "end_d_mm": 2 * end,
        "shank_mm": length - 2 * bevel,
        "source": row["source"],
    }


def ring(ctx: Ctx, standard: str, d: float, seated: bool) -> tuple[MeshModel, dict[str, Any]]:
    import manifold3d as md

    _standard(standard, "DIN471")
    row = size_row(ctx, "din471", f"{d:g}", param="d_mm")
    dg, width, t, free, hole, b = (
        positive(row, k)
        for k in ("groove_d_mm", "groove_w_mm", "thickness_mm", "free_id_mm", "lug_hole_mm", "radial_width_mm")
    )
    if not free < dg < d or t >= width:
        raise CadError(
            "E_SCHEMA_INVALID", "the retaining ring and shaft groove are inconsistent", "check the din471 table"
        )
    inner = (dg if seated else free) / 2
    # Eccentric band and two rounded plier ears give a clearance envelope.
    # Thickness, shaft groove, free ID and hole dimensions are tabulated.
    ecc = 0.15 * b
    body = md.CrossSection.circle(inner + b - ecc, 256).translate((-ecc, 0))
    lug = hole / 2 + max(0.35, t * 0.55)
    gap = max(0.3, t * 0.7)
    cy = lug + gap / 2
    cx = math.sqrt((inner + lug) ** 2 - cy**2)
    for sign in (-1, 1):
        body += md.CrossSection.circle(lug, 96).translate((cx, sign * cy))
    body -= md.CrossSection.circle(inner / math.cos(math.pi / 256), 256)
    body -= md.CrossSection.square((2 * d, gap), center=True).translate((d, 0))
    for sign in (-1, 1):
        body -= md.CrossSection.circle(hole / (2 * math.cos(math.pi / 96)), 96).translate((cx, sign * cy))
    out = _wrap(ctx, body.extrude(t), "ring")
    if out.genus() != 2:
        raise CadError(
            "E_GEOM_OP_FAILED", "the plier holes or ring split are obstructed", "check the tabulated lug dimensions"
        )
    return out, {
        "groove_d_mm": dg,
        "groove_w_mm": width,
        "thickness_mm": t,
        "free_id_mm": free,
        "modeled_id_mm": 2 * inner,
        "plier_hole_mm": hole,
        "volume_mm3": out.volume_mm3(),
        "source": row["source"],
    }


def seal(inner: float, cs: float, kind: str, depth: float | None, fill: float) -> dict[str, float]:
    """Free ring on an unchanged mean diameter with a rectangular gland, no stretch or swell."""
    if not 0 < fill < 100:
        raise CadError(
            "E_PARAM_RANGE", "fill must leave free volume", "choose 0 < target_fill_pct < 100", param="target_fill_pct"
        )
    squeeze = {"static_radial": 0.20, "dynamic_radial": 0.12, "face": 0.25}[kind]
    depth = cs * (1 - squeeze) if depth is None else depth
    area = math.pi * cs**2 / 4
    width = max(cs, area / (depth * fill / 100))
    mean = inner + cs
    if (kind == "face" and width >= mean) or (kind != "face" and depth >= mean):
        raise CadError("E_PARAM_RANGE", "gland collapses at the centreline", "increase id_mm or adjust depth_mm")
    return {
        "groove_width_mm": width,
        "groove_depth_mm": depth,
        "squeeze_pct": 100 * (cs - depth) / cs,
        "fill_pct": 100 * area / (width * depth),
        "mean_d_mm": mean,
        "ring_volume_mm3": math.pi * mean * area,
        "groove_volume_mm3": math.pi * mean * width * depth,
    }


def _parse(profile: str) -> tuple[str, dict[str, float]]:
    spec = re.sub(r"\s+", "", profile.lower()).replace("×", "x")
    match = re.fullmatch(
        r"(square|rect|round|circle|tube|box|angle|channel|i)(\d+(?:\.\d+)?(?:x\d+(?:\.\d+)?){0,3})", spec
    )
    fix = "use square20, rect40x20, round16, tube20x2, box30x20x2, angle30x20x2, channel25x40x3 or i30x60x3x4"
    if not match:
        raise CadError("E_PARAM_RANGE", "unrecognized stock section", fix, param="profile")
    name = match[1]
    nums = [float(x) for x in match[2].split("x")]
    shape = {"square": "rect", "round": "circle", "box": "rect_tube"}.get(name, name)
    axes = {"rect": ("b", "h"), "circle": ("d",), "tube": ("od", "t"), "rect_tube": ("b", "h", "t")}.get(
        shape, ("b", "h", "tw", "tf")
    )
    if name == "square":
        if len(nums) != 1:
            raise CadError("E_PARAM_TYPE", "square takes one side dimension", fix, param="profile")
        nums *= 2
    if len(nums) == 3 and len(axes) == 4:
        nums.append(nums[-1])
    if len(nums) != len(axes) or any(not 0 < x <= 1e6 for x in nums):
        raise CadError("E_PARAM_RANGE", "invalid stock dimensions", fix, param="profile")
    return shape, dict(zip(axes, nums))


def extrusion(ctx: Ctx, profile: str, length: float, material: str | None) -> tuple[MeshModel, dict[str, Any]]:
    import manifold3d as md

    shape, d = _parse(profile)
    result = ctx.call("calc.section", shape=shape, dims={k + "_mm": v for k, v in d.items()})
    props = result.data
    cx, cy = props["centroid_mm"]
    if shape in ("circle", "tube"):
        diameter = d["d"] if shape == "circle" else d["od"]
        cs = md.CrossSection.circle(diameter / 2, 256)
        if shape == "tube":
            cs -= md.CrossSection.circle(diameter / 2 - d["t"], 256)
    else:
        width, height = d["b"], d["h"]
        rect = md.CrossSection.square
        cs = rect((width, height))
        if shape == "rect_tube":
            t = d["t"]
            cs -= rect((width - 2 * t, height - 2 * t)).translate((t, t))
        elif shape in ("i", "angle", "channel"):
            tw, tf = d["tw"], d["tf"]
            cs = rect((width, tf))
            cs += rect((tw, height)).translate(((width - tw) / 2 if shape == "i" else 0, 0))
            if shape != "angle":
                cs += rect((width, tf)).translate((0, height - tf))
        cs = cs.translate((-cx, -cy))
    out = _wrap(ctx, cs.extrude(length), "stock")
    area = float(props["area_mm2"])
    if not math.isclose(out.volume_mm3(), area * length, rel_tol=0.0002):
        raise CadError(
            "E_GEOM_OP_FAILED",
            "the meshed section does not reproduce the analytic area",
            "increase the smallest section dimension",
        )
    density = None
    if material:
        profile_record = ctx.profile(material)
        if not str(material).startswith("material:") or not profile_record.get("density_g_cm3"):
            raise CadError(
                "E_PROFILE_INVALID",
                "a material density is required",
                "select a material profile with density_g_cm3",
                param="material",
            )
        density = float(profile_record["density_g_cm3"])
    return out, {
        "area_mm2": area,
        "ixx_mm4": props["ixx_mm4"],
        "iyy_mm4": props["iyy_mm4"],
        "centroid_mm": props["centroid_mm"],
        "volume_mm3": area * length,
        "density_g_cm3": density,
        "material_profile": material,
        "mass_g": area * length * density / 1000 if density is not None else None,
    }

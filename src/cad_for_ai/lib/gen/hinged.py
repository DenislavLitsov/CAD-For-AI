"""An open-for-print clamshell with supported hinge knuckles and a separate closed-home assembly."""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Any

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
from cad_for_ai.kernel.carry import resolves
from cad_for_ai.kernel.mesh import MeshModel

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx


def _tray(
    width: float,
    depth: float,
    height: float,
    wall: float,
    root: float,
    radius: float,
    gap: float,
    sign: int,
    feature: str,
) -> MeshModel:
    """The web touches a knuckle post on its own side only and runs all the way to the bed."""

    def block(x0: float, x1: float, y0: float, y1: float, h: float, z: float = 0.0) -> Any:
        y = y0 if sign == 1 else -y1
        return manifold3d.Manifold.cube((x1 - x0, y1 - y0, h)).translate((x0, y, z))

    outer = block(0, width, root, root + depth, height)
    inner = block(wall, width - wall, root + wall, root + depth - wall, height, wall)
    solid = outer - inner
    panel = width / 3
    for i in (0, 2) if sign == 1 else (1,):
        # Overlap the outer cylindrical skin while leaving the conical pockets intact.
        web = block(i * panel + gap, (i + 1) * panel - gap, radius - 0.4 * min(wall, 1.5), root + 0.5 * wall, height)
        solid += web
    panel = "base" if sign == 1 else "lid"
    return MeshModel.from_manifold(solid, feature=f"{feature}_{panel}", roles_by_normal=True)


def build(ctx: Ctx, inner: tuple[float, ...], wall: float, printer: str) -> tuple[dict[str, Any], dict[str, Any]]:
    nozzle = float(ctx.profile(printer).get("nozzle_mm") or 0.4)
    if min(inner) <= 0 or wall < 2 * nozzle - 1e-9:
        raise CadError(
            "E_PARAM_RANGE",
            "the cavity must be positive with at least two nozzle widths of wall",
            "increase inner_mm or wall_mm for this printer",
            param="inner_mm" if min(inner) <= 0 else "wall_mm",
        )
    ox, oy, oz = (size + 2 * wall for size in inner)
    h = oz / 2
    radius = max(2.0, 4 * nozzle)
    if ox < max(21, 10 * radius) or h < radius + max(1.2, 3 * nozzle) + 0.5:
        raise CadError(
            "E_PARAM_RANGE",
            "the box is too small to hold three print-in-place knuckles",
            "increase the X length and Z height of inner_mm",
            param="inner_mm",
        )
    feature = ctx.feature
    hinge = f"{feature}_hinge"
    origin = (0.0, 0.0, h)
    try:
        result = ctx.call(
            "print.pip_hinge",
            save_as=f"{feature}_tmp_hinge",
            origin_mm=list(origin),
            axis="+x",
            feature=hinge,
            knuckles=[{"part": p, "length_mm": ox / 3} for p in "aba"],
            pin_r_mm=radius,
            printer=printer,
        )
    except CadError as exc:
        if exc.code != "E_PARAM_RANGE":
            raise
        raise CadError(
            "E_PARAM_RANGE",
            f"hinge does not fit: {exc.msg}",
            "increase the X length or Z height, or change printer profile",
            param="inner_mm",
        ) from exc

    def load(role: str) -> MeshModel:
        return ctx.load(result.models[role], "mesh")

    body = load("out")
    gap = float(result.data["face_gap_mm"])
    r = float(result.data["knuckle_r_mm"])
    root = r + max(gap, 2 * nozzle)
    if min(inner[2], ox / 3) <= 2 * gap:
        raise CadError("E_PARAM_RANGE", "the hinge gap consumes the tray", "use a larger box", param="inner_mm")
    # Two equal-depth trays print with their broad faces down. At the closed
    # position the tray lips face each other across one axial-fit clearance.
    base_panel = _tray(ox, oy, h - gap / 2, wall, root, r, gap, 1, feature)
    lid_panel = _tray(ox, oy, h - gap / 2, wall, root, r, gap, -1, feature)
    base = base_panel.boolean(load("add_a"), "union", feature=feature, ctx=ctx)
    lid = lid_panel.boolean(load("add_b"), "union", feature=feature, ctx=ctx)
    printed = base.boolean(lid, "union", feature=feature, ctx=ctx)
    if base.bodies() != 1 or lid.bodies() != 1 or printed.bodies() != 2:
        raise CadError(
            "E_GEOM_OP_FAILED",
            "the hinge or its attachment lost connectivity",
            "use a larger tray or different fit profile",
            param="inner_mm",
        )
    for role, model in (("pin", base), ("pocket", lid)):
        if not model.names.ids(f"{hinge}.{role}"):
            raise CadError("E_GEOM_OP_FAILED", f"the {role} did not survive attachment", "increase the hinge size")
    printed = printed.evolve(intents=body.intents)
    base = base.evolve(intents=tuple(i for i in body.intents if i.kind == "solid_zone"))
    joint = Joint("lid_open", "revolute", "base", "lid", origin, (1.0, 0.0, 0.0), (0.0, 180.0))
    close = np.diag([1.0, -1.0, -1.0, 1.0])
    close[2, 3] = oz
    intents = tuple(
        dataclasses.replace(
            i, targets=tuple(("lid/" if name.endswith(".pocket") else "base/") + name for name in i.targets)
        )
        for i in body.intents
        if i.kind == "clearance"
    )
    assembly = AsmModel(
        parts={
            "base": PartRef(base.version_hash(), f"{feature}-base"),
            "lid": PartRef(lid.version_hash(), f"{feature}-lid"),
        },
        placements={"lid": close},
        joints=(joint,),
        intents=intents,
    ).with_parts({"base": base, "lid": lid})
    # Automatic carry also tries to attach both sides' checks to each separate
    # tray. Verify the actual print and motion targets before explaining those
    # component warnings. An unresolved target on the box is a geometry error.
    for model in (printed, base, assembly):
        for intent in model.intents:
            for target in intent.targets:
                if not resolves(model, target):
                    raise CadError(
                        "E_GEOM_OP_FAILED",
                        f"hinge target {target} missing from {intent.id}",
                        "increase the tray dimensions or review the hinge clearance",
                    )
    ctx.resolve_warning(
        "W_INTENT_LOST",
        "individual trays omit checks for the other tray. Use models.out for print checks and models.assembly for motion",
    )
    low, high = printed.bbox()
    nominal_gap = next(float(i.params["min_gap_mm"]) for i in body.intents if i.kind == "clearance")
    models = {"out": printed, "base": base, "lid": lid, "assembly": assembly}
    data = {
        "outer_mm": [ox, oy, oz],
        "range_max_deg": 180.0,
        "joint": joint.name,
        "pin_gap_mm": nominal_gap,
        "rim_gap_mm": gap,
        "print_size_mm": np.subtract(high, low).tolist(),
        "closed_size_mm": [ox, oy + root + r, oz],
        "volume_mm3": printed.volume_mm3(),
    }
    return models, data

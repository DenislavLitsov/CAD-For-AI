"""Create a new project without overwriting existing files or executing project code."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import TYPE_CHECKING

from cad_for_ai.core.workspace import CONFIG_FILE, Workspace, _unsuitable

if TYPE_CHECKING:
    from cad_for_ai.kernel.asm import AsmModel
    from cad_for_ai.kernel.mesh import MeshModel


def new_project(parent: Path, name: str | None = None) -> Path:
    """Reserve a fresh directory. Only an automatically chosen name can gain a suffix."""
    parent = parent.expanduser().absolute()
    if parent.resolve() != parent or _unsuitable(parent, implicit=True):
        raise ValueError("Choose a local projects folder outside system directories.")
    title = name if name is not None else "Gearbox"
    if (
        not isinstance(title, str)
        or not 1 <= len(title) <= 80
        or title != title.strip()
        or title.startswith(".")
        or title.endswith(".")
        or re.search(r'[\\/:*?"<>|\x00-\x1f]', title)
        or re.fullmatch(r"(?i)(?:aux|con|prn|nul|com[1-9]|lpt[1-9])(?:\..*)?", title)
    ):
        raise ValueError("Use a single project name with 1 to 80 characters and no path separators.")
    parent.mkdir(parents=True, exist_ok=True)
    for i in range(1, 1001):
        path = parent / (title if i == 1 else f"{title} {i}")
        try:
            path.mkdir()
        except FileExistsError as exc:
            if name is not None:
                raise ValueError("A project with that name already exists. Choose a new name.") from exc
            continue
        # A new empty project nested under another workspace must be discoverable
        # by a CLI or AI client before the first model is saved.
        with (path / CONFIG_FILE).open("x", encoding="utf-8") as marker:
            marker.write('{"cadforai": 1}\n')
        return path
    raise ValueError("Choose a new project name.")


def _hinged_plates(
    base: MeshModel, lid: MeshModel, pivot: tuple[float, float, float], closed_z: float
) -> dict[str, MeshModel]:
    """Make integral hinge knuckles and a captive pin. Local barrel coordinates run along Y."""
    from manifold3d import CrossSection, Manifold

    from cad_for_ai.kernel.mesh import MeshModel

    def barrel(width, radius=3.5):
        return Manifold.cylinder(width, radius, quality=64, center=True).rotate((90, 0, 0))

    # Each outer ear has a sloping foot embedded in the base. Its upper edge
    # stays outside the 4 mm swing radius of the unmodified lid edge.
    foot = CrossSection([(-3.5, -5.5), (0.5, -10), (5.5, -10), (5.5, -6), (3.5, -3.5), (3.5, 0), (-3.5, 0)])
    ear = Manifold.extrude(foot, 11).rotate((90, 0, 0)).translate((0, 5.5, 0)) + barrel(11)
    outer = [
        MeshModel.from_manifold(ear.translate((0, y, 0)), feature=name, role="knuckle").translate(pivot)
        for y, name in ((-15.5, "hinge_front"), (15.5, "hinge_rear"))
    ]
    base = base.boolean(outer, "union", feature="mount", expect_bodies=1)

    # The moving knuckle fills the 20 mm slot with 0.4 mm end play per side.
    # Its leaf merges into the lid so it follows the very same rigid transform.
    lid_axis = (pivot[0], pivot[1], pivot[2] - closed_z)
    leaf = Manifold.cube((6, 19.2, 2)).translate((0, -9.6, 0))
    middle = MeshModel.from_manifold(barrel(19.2) + leaf, feature="hinge_middle", role="knuckle")
    lid = lid.boolean(middle.translate(lid_axis), "union", feature="leaf", expect_bodies=1)

    # Drill after the unions so the leaf and both feet never obstruct the pin.
    bore = MeshModel.from_manifold(barrel(44, 1.8), feature="hinge_bore", role="wall")
    base = base.boolean(bore.translate(pivot), "cut", feature="bore", expect_bodies=1)
    lid = lid.boolean(bore.translate(lid_axis), "cut", feature="bore", expect_bodies=1)

    # Revolve the shaft and its two chamfered retaining heads as one solid.
    # The 3 mm pin has 0.3 mm radial clearance and each head clears its ear by 0.4 mm.
    half = [(0, 22.8), (2.15, 22.8), (2.65, 22.3), (2.65, 21.4), (1.5, 21.4)]
    profile = CrossSection([(r, -y) for r, y in half] + half[::-1])
    pin = Manifold.revolve(profile, quality=64).rotate((90, 0, 0))
    return {"base": base, "lid": lid, "hinge_pin": MeshModel.from_manifold(pin, feature="hinge_pin")}


def _gear_post(part: str, x: float, base_top: float, gear_bottom: float, gear_top: float, bore: float) -> MeshModel:
    """Turn a shoulder and a chamfered axle as one solid on the gear's joint axis."""
    from manifold3d import CrossSection, Manifold

    from cad_for_ai.kernel.mesh import MeshModel

    shaft = bore / 2 - 0.30
    seat = gear_bottom - 0.25
    # Embed the foot in the plate. The upper bevel is entirely above the running
    # surface. The gear can be lifted off with the lid open, without a separate cap.
    profile = CrossSection(
        [
            (0, base_top - 0.5),
            (4, base_top - 0.5),
            (4, seat - 0.25),
            (3.75, seat),
            (shaft, seat),
            (shaft, gear_top + 0.2),
            (shaft - 0.3, gear_top + 0.5),
            (0, gear_top + 0.5),
        ]
    )
    post = Manifold.revolve(profile, quality=64).translate((x, 0, 0))
    return MeshModel.from_manifold(post, feature=f"{part}_axle", role="post")


def _gearbox(scratch: Path) -> AsmModel:
    """Align the hinge pin and both fixed gear axles with their revolute joints."""

    import numpy as np

    from cad_for_ai import call
    from cad_for_ai.kernel.asm import Joint

    def run(op, **params):
        return call(op, workspace=scratch, cache=False, **params).unwrap()

    def geometry(op, **params):
        return run(op, **params).models["out"]

    def transform(x=0.0, z=0.0, phase=0.0):
        c, s = math.cos(phase), math.sin(phase)
        return np.array([[c, -s, 0, x], [s, c, 0, 0], [0, 0, 1, z], [0, 0, 0, 1]], dtype=float)

    pivot = (-40.0, 0.0, 8.0)
    closed_z = 9.0
    base = geometry("mesh.primitive", shape="box", size_mm=[72, 48, 4], feature="base")
    lid = geometry("mesh.primitive", shape="box", size_mm=[72, 48, 2], feature="lid")
    models = _hinged_plates(base, lid, pivot, closed_z)
    hinge = Joint("hinge", "revolute", "base", "lid", pivot, (0, -1, 0), (0, 110), home=65)
    placement = {
        "lid": hinge.motion(hinge.home) @ transform(z=closed_z),
        "hinge_pin": transform(pivot[0], pivot[2]),
    }
    joints = [hinge, Joint("pin_mount", "fixed", "base", "hinge_pin", pivot, hinge.axis)]
    # Pitch diameters are 18 and 36 mm. Separate centres by 27 mm and phase the
    # wheel by half a tooth. One full turn of the input produces half a reverse turn.
    first, second = 18, 36
    sizes = {"module_mm": 1, "width_mm": 4}
    pair = run("calc.gear_pair", teeth_1=first, teeth_2=second, **sizes).data
    left = -pair["pitch_d2_mm"] / 2
    right = left + pair["center_distance_mm"]
    base_top = float(base.bbox()[1][2])
    gear_bottom = base_top + 1
    bore = 5.0
    posts = []
    for part, drive, teeth, x, phase in (
        ("pinion", "input", first, left, 0),
        ("wheel", "output", second, right, math.pi / second),
    ):
        # A 0.1 micrometre flank target keeps the demo light while preserving
        # the gear clearance. User-created gears retain their default precision.
        models[part] = geometry(
            "std.gear", **sizes, teeth=teeth, bore_mm=bore, backlash_mm=0.15, flank_tol_mm=0.0001, feature=part
        )
        low, high = models[part].bbox()
        gear_top = gear_bottom + float(high[2] - low[2])
        posts.append(_gear_post(part, x, base_top, gear_bottom, gear_top, bore))
        placement[part] = transform(x, gear_bottom - float(low[2]), phase)
        joints.append(Joint(drive, "revolute", "base", part, (x, 0, 0), (0, 0, 1), (-180, 180)))
    models["base"] = models["base"].boolean(posts, "union", feature="gear_mount", expect_bodies=1)
    return geometry(
        "asm.create",
        parts=models,
        materials={name: "material:pla" for name in models},
        placements={name: matrix.tolist() for name, matrix in placement.items()},
        joints=[joint.to_dict() for joint in joints],
        couplings=[{"driver": "input", "driven": "output", "ratio": pair["coupling_ratio"]}],
    )


def create_sample(ws: Workspace, scratch: Path) -> dict:
    """Build the demonstration in the isolated geometry worker, then save named versions."""
    from concurrent.futures import ThreadPoolExecutor
    from importlib.util import find_spec

    # Register the common kernel and fixture definitions before starting either
    # geometry path. A cold Python process must not import both trees at once.
    from cad_for_ai.kernel.fixtures import get_fixture

    if ws.names(include_trashed=True):
        raise ValueError("Choose an empty workspace for the example.")
    # Loading the B-rep kernel for the bracket dominates a cold start. Its
    # construction is independent of the mesh assembly and uses no workspace.
    # Join it before publishing any part of the project, even on failure.
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="sample-bracket") as pool:
        part = (
            pool.submit(get_fixture, "bracket", kernel="brep") if find_spec("build123d") and find_spec("OCP") else None
        )
        rig = _gearbox(scratch)
        first, _ = get_fixture("plate_holes", d_mm=5)
        second, _ = get_fixture("plate_holes", d_mm=6)
        bracket = part.result()[0] if part else None
    with ws.lock():
        if ws.names(include_trashed=True):
            raise ValueError("A model was saved while preparing this example. Start in an empty project.")
        if bracket is not None:
            ws.save(bracket, "bracket", op="viewer.sample", result=None)
        earlier = ws.save(first, "plate", op="viewer.sample", result=None)
        ws.save(second, "plate", op="viewer.sample", result=None, parent=earlier.hash)
        saved = ws.save(rig, "gearbox", op="viewer.sample", result=None)
    return {"model": "gearbox", "v": saved.version, "hash": saved.hash}

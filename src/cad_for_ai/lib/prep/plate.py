"""Build one editable print layout from mesh solids, B-reps or individual assembly parts."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.asm import AsmModel, PartRef
from cad_for_ai.kernel.plate import MAX_INSTANCES, PLATE_KEY, TOL_MM, Bed, Layout, inspect_plate, vector
from cad_for_ai.lib.prep.arrange import Item, pack
from cad_for_ai.lib.prep.place import clean_matrix, euler_matrix, euler_xyz, plate_matrix, rotation_to

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.model import Model

_ID = re.compile(r"[a-z][a-z0-9_]{0,63}")


def _problem(message: str, param: str = "placements") -> CadError:
    return CadError("E_PARAM_RANGE", message, "Review the models and placements in print.plate.", param=param)


def _rotation(model: Model, points: np.ndarray, settings: dict) -> np.ndarray:
    angles = vector(settings.get("rotate_deg", [0, 0, 0]), 3, "rotate_deg")
    rotation = euler_matrix(angles)
    if "face" not in settings:
        return rotation
    from cad_for_ai.kernel.select import select

    face = settings["face"]
    if not isinstance(face, str) or not 1 <= len(face) <= 512 or "::" in face:
        raise _problem("Choose one local face name on the part.")
    if angles[0] or angles[1]:
        raise _problem("With a face down, only the Z rotation may be non-zero.")
    selected = select(model, face, one=True)
    if selected.kind != "face" or len(selected.ids) != 1:
        raise _problem(f"{face} must identify exactly one flat face.")
    props = model.face_props(selected.ids[0])  # type: ignore[attr-defined]
    if props.type != "plane" or props.normal is None:
        raise _problem(f"{face} is not planar. Choose a flat outside face.")
    normal = np.asarray(props.normal)
    if float(((points - props.centroid_mm) @ normal).max()) > TOL_MM:
        raise _problem(f"{face} is recessed. Choose an outside face that can rest on the bed.")
    return clean_matrix(rotation @ rotation_to(normal, [0, 0, -1]))


def _auto(turned: list[np.ndarray], bed: Bed, rotate: bool) -> list[tuple[tuple[float, float], float]]:
    x, y, _ = bed.dimensions
    # The common packer reserves half a gap per side. Compensate for a user-selected
    # edge margin, then undo that change of coordinates about the physical bed centre.
    width, depth = x - 2 * bed.edge, y - 2 * bed.edge
    items = []
    for i, points in enumerate(turned):
        w, d = np.ptp(points[:, :2], axis=0)
        if not ((w <= width + 1e-9 and d <= depth + 1e-9) or (rotate and d <= width + 1e-9 and w <= depth + 1e-9)):
            raise _problem(
                f"Item {i + 1} ({w:.2f} × {d:.2f} mm) does not fit inside the edge margin. Turn it or use a larger bed."
            )
        items.append(Item(i, float(w), float(d), 0.0))
    packed = pack(items, width + bed.gap, depth + bed.gap, bed.gap, rotate)
    plates = 1 + max(p.plate for p in packed)
    if plates > 1:
        raise _problem(
            f"Automatic arrangement needs {plates} plates. Remove parts, change orientation or position them manually."
        )
    offset = bed.edge - bed.gap / 2
    return [((p.x + offset, p.y + offset), p.rotation_deg) for p in packed]


def build_plate(
    models: Mapping[str, Model],
    placements: Mapping[str, dict],
    bed: Bed,
    *,
    rotate: bool = True,
    ctx: Ctx | None = None,
) -> tuple[AsmModel, Layout]:
    """Source frames are intrinsic to the parts. Joint positions and exploded display offsets never enter the layout."""
    from cad_for_ai.kernel.convert import to_mesh

    if not isinstance(models, Mapping) or not 1 <= len(models) <= MAX_INSTANCES:
        raise _problem(f"A single plate accepts 1 to {MAX_INSTANCES} instances.", "models")
    if not isinstance(placements, Mapping) or placements.keys() - models.keys():
        raise _problem("Placements must be keyed by the supplied instance names.")
    if not all(isinstance(n, str) and _ID.fullmatch(n) for n in models):
        raise _problem(
            "Use lowercase instance names starting with a letter, then letters, numbers or underscores, up to 64 characters.",
            "models",
        )
    names = sorted(models)
    meshes = {}
    materials = {}
    rotations = []
    turned = []
    given = []
    converted = {}
    for name in names:
        if ctx is not None:
            ctx.check_cancel()
        source = models[name]
        settings = placements.get(name, {})
        if not isinstance(settings, dict) or settings.keys() - {"part", "face", "rotate_deg", "at_mm"}:
            raise _problem(f"{name} accepts part, face, rotate_deg and at_mm only.")
        if isinstance(source, AsmModel):
            part = settings.get("part")
            if not isinstance(part, str) or part not in source.parts:
                raise _problem(f"Select the assembly part for {name} with part.")
            materials[name] = source.parts[part].material
            source = source.part_model(part)
        elif "part" in settings:
            raise _problem(f"{name} is not an assembly. Omit part.")
        if ctx is not None and isinstance(settings.get("face"), str):  # "rig::lid/lid.top" is lid.top of the part lid
            face = ctx.selector(settings["face"], models[name])
            front, slash, local = face.partition("/")
            if slash and front != settings.get("part"):
                raise _problem(
                    f"{face} is on another part than {settings.get('part') or name}. Choose a face of this one."
                )
            settings = {**settings, "face": local if slash else face}
        if source.kind not in {"mesh", "brep", "surface"}:
            raise CadError(
                "E_KERNEL_MISMATCH", f"{name} needs a solid.", "Use a closed mesh or solid B-rep.", param="models"
            )
        identity = source.version_hash()
        if identity not in converted:
            converted[identity] = ctx.load(source, "mesh") if ctx else to_mesh(source, tol_mm=0.01, angle_deg=2.0)
        mesh = meshes[name] = converted[identity]
        points = mesh.arrays()[0]
        if not len(points) or not mesh.volume_mm3() > 0:
            raise _problem(f"{name} has no printable solid volume.", "models")
        rotation = _rotation(source, points, settings)
        rotations.append(rotation)
        turned.append(points @ rotation.T)
        if "at_mm" in settings:
            given.append((vector(settings["at_mm"], 2, "at_mm"), 0.0))
    if given and len(given) != len(models):
        raise _problem("Give at_mm for all parts for manual placement, or omit all centres to arrange them.")
    spots = given or _auto(turned, bed, rotate)
    transforms = {}
    refs = {}
    for i, name in enumerate(names):
        xy, turn = spots[i]
        m = plate_matrix(turned[i], turn, xy)
        m[:3, :3] = m[:3, :3] @ rotations[i]
        transforms[name] = clean_matrix(m)
        digest = meshes[name].version_hash()
        refs[name] = PartRef(digest, f"{name}@{digest}", materials.get(name))
    model = AsmModel(parts=refs, placements=transforms, meta={PLATE_KEY: bed.json()}).with_parts(meshes)
    return model, inspect_plate(model)


def edit_settings(layout: Layout) -> dict[str, dict]:
    """Recover the editable values from actual transforms, including an agent's saved layout."""
    return {
        name: {"at_mm": item["at_mm"], "rotate_deg": list(euler_xyz(np.asarray(item["matrix"])))}
        for name, item in layout.positions.items()
    }

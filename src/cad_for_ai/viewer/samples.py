"""Create a new project without overwriting existing files or executing project code."""

from __future__ import annotations

import math
import re
from pathlib import Path

from cad_for_ai.core.workspace import CONFIG_FILE, Workspace, _unsuitable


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


def create_sample(ws: Workspace, scratch: Path) -> dict:
    """Build the demonstration in the isolated geometry worker, then save named versions."""
    from importlib.util import find_spec

    import numpy as np

    from cad_for_ai import call
    from cad_for_ai.kernel.asm import AsmModel, Coupling, Joint, PartRef
    from cad_for_ai.testing import fixture_model

    if ws.names():
        raise ValueError("Choose an empty workspace for the example.")

    def geometry(op, **params):
        return call(op, workspace=scratch, cache=False, **params).unwrap().models["out"]

    def transform(x=0.0, z=0.0, phase=0.0):
        c, s = math.cos(phase), math.sin(phase)
        return np.array([[c, -s, 0, x], [s, c, 0, 0], [0, 0, 1, z], [0, 0, 0, 1]], dtype=float)

    models = {
        "base": geometry("mesh.primitive", shape="box", size_mm=[72, 48, 4], feature="base"),
        "lid": geometry("mesh.primitive", shape="box", size_mm=[72, 48, 2], feature="lid"),
    }
    # Pitch diameters are 18 and 36 mm. Separate centres by 27 mm and phase the
    # wheel by half a tooth. One full turn of the input produces half a reverse turn.
    angle = math.radians(65)
    c, s = math.cos(angle), math.sin(angle)
    raised = np.array([[c, 0, -s, 0], [0, 1, 0, 0], [s, 0, c, 0], [0, 0, 0, 1]])
    placement = {"lid": transform(-36, 8) @ raised @ transform(36, 1)}
    joints = [Joint("hinge", "revolute", "base", "lid", (-36, 0, 8), (0, -1, 0), (0, 110), home=65)]
    for part, drive, teeth, x, phase in (("pinion", "input", 18, -18, 0), ("wheel", "output", 36, 9, math.pi / 36)):
        models[part] = geometry(
            "std.gear", module_mm=1, teeth=teeth, width_mm=4, bore_mm=5, backlash_mm=0.15, feature=part
        )
        low, _ = models[part].bbox()
        placement[part] = transform(x, 3 - float(low[2]), phase)
        joints.append(Joint(drive, "revolute", "base", part, (x, 0, 0), (0, 0, 1), (-180, 180)))
    rig = AsmModel(
        parts={key: PartRef(value.version_hash(), key, "material:pla") for key, value in models.items()},
        placements=placement,
        joints=tuple(joints),
        couplings=(Coupling("input", "output", -0.5),),
    ).with_parts(models)
    first, _ = fixture_model("plate_holes", d_mm=5)
    second, _ = fixture_model("plate_holes", d_mm=6)
    bracket = fixture_model("bracket", kernel="brep")[0] if find_spec("build123d") else None
    with ws.lock():
        if ws.names():
            raise ValueError("A model was saved while preparing this example. Start in an empty project.")
        if bracket is not None:
            ws.save(bracket, "bracket", op="viewer.sample", result=None)
        earlier = ws.save(first, "plate", op="viewer.sample", result=None)
        ws.save(second, "plate", op="viewer.sample", result=None, parent=earlier.hash)
        saved = ws.save(rig, "gearbox", op="viewer.sample", result=None)
    return {"model": "gearbox", "v": saved.version, "hash": saved.hash}

"""Check the travel bounds used to rule out collisions between sweep samples."""

import itertools

import numpy as np

from cad_for_ai.kernel.asm import AsmModel, Coupling, Joint, PartRef
from cad_for_ai.lib.kin.sweep import motion_bounds
from cad_for_ai.testing import fixture_model


def test_nested_slide_extension_and_common_rotation():
    # As the arm rotates, the tip's rotation radius grows by another 60 mm.
    # The guide shares the arm rotation, so only slide and wrist affect its gap to the tip.
    cube, _ = fixture_model("cube", size_mm=2)
    parts = dict.fromkeys(("base", "arm", "guide", "slide", "tip"), cube)
    origin = (0, 0, 0)
    home = np.eye(4)
    home[0, 3] = 4
    asm = AsmModel(
        parts={name: PartRef(cube.version_hash(), name) for name in parts},
        placements={"tip": home},
        joints=(
            Joint("turn", "revolute", "base", "arm", origin),
            Joint("mount", "fixed", "arm", "guide", origin),
            Joint("extend", "prismatic", "arm", "slide", origin, (1, 0, 0)),
            Joint("tilt", "revolute", "slide", "tip", (4, 0, 0), (0, 1, 1)),
        ),
        couplings=(Coupling("turn", "extend", 0.25), Coupling("turn", "tilt", -0.5)),
    ).with_parts(parts)
    pairs = [("base", "tip"), ("guide", "tip"), ("arm", "guide")]
    (bounds,) = motion_bounds(asm, pairs, [{"turn": 0}, {"turn": 240}])
    assert bounds["arm", "guide"] == 0
    assert 60 < bounds["guide", "tip"] < bounds["base", "tip"]
    lo, hi = cube.bbox()
    corners = np.array([[*point, 1] for point in itertools.product(*zip(lo, hi))]).T
    steps = 96
    previous = {}
    for angle in np.linspace(0, 240, steps + 1):
        frames = asm.pose({"turn": angle})
        for pair in pairs:
            a, b = pair
            relative = np.linalg.solve(frames[a], frames[b] @ corners)[:3]
            if pair in previous:
                travel = np.linalg.norm(relative - previous[pair], axis=0)
                assert travel.max() <= bounds[pair] / steps + 1e-10
            previous[pair] = relative

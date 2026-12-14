"""Unit tests of lib/heightmap/cnc.py: setups, the drill series, the holes table, stock faces, the inner radius and
pockets on depth stacks."""

from __future__ import annotations

import math

import manifold3d as m3d
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.heightmap import cnc
from cad_for_ai.lib.heightmap import visibility as vis


def _mesh(m: m3d.Manifold) -> MeshModel:
    return MeshModel.from_manifold(m, feature="part", roles_by_normal=True)


def test_parse_setups() -> None:
    """Tokens and vectors give unit directions; an unknown word is E_PARAM_TYPE with a retry; [] is E_PARAM_RANGE."""
    dirs = cnc.parse_setups(["-z", (1, 0, 0)])
    assert dirs[0].tolist() == [0.0, 0.0, -1.0] and dirs[1].tolist() == [1.0, 0.0, 0.0]
    with pytest.raises(CadError) as info:
        cnc.parse_setups(["sideways"])
    assert info.value.code == "E_PARAM_TYPE" and info.value.retry == {"setups": ["-z"]}
    with pytest.raises(CadError):
        cnc.parse_setups([])


@pytest.mark.parametrize(
    ("d", "standard"),
    [(5.0, True), (3.3, True), (12.9, True), (5.05, False), (0.5, False), (14.5, True), (14.3, False), (25.0, False)],
)
def test_jobber_drill_series(d: float, standard: bool) -> None:
    """DIN 338 / ISO 235 jobber drills: 0.1 mm steps from 1.0 to 13.0 mm, 0.5 mm steps to 20 mm."""
    assert cnc.is_standard_drill(d) is standard


def test_hole_report() -> None:
    """A d 4 hole 50 deep is 12.5 x d (deep); d 4.25 matches no jobber size but a listed 4.25 drill (fine); d 7.77 is
    nonstandard; d 30 is milled (not counted); rows without a diameter are skipped."""
    table = {
        "cols": ["ref", "d_mm", "depth_mm"],
        "rows": [["a", 4.0, 50.0], ["b", 4.25, 5.0], ["c", 7.77, 5.0], ["d", 30.0, 5.0], ["e", None, 5.0]],
    }
    drills = [cnc.Tool("tool:drill_x", "drill", 4.25)]
    rep = cnc.hole_report(table, drills)
    assert rep["holes"] == 4
    assert [h["ref"] for h in rep["deep"]] == ["a"]
    assert [h["ref"] for h in rep["nonstandard"]] == ["c"]
    assert cnc.hole_report(None, drills) == {"holes": 0, "deep": [], "nonstandard": []}


def test_stock_mask_of_a_box_is_everything() -> None:
    """Every face of a box lies on its bounding box, facing out: all samples are stock, none of a sphere's except
    at its six poles (none of the samples here)."""
    box = _mesh(m3d.Manifold.cube((10, 20, 5)))
    s = vis.surface_points(box, spacing_mm=2.0)
    assert cnc.stock_mask(box, s).all()
    ball = _mesh(m3d.Manifold.sphere(5.0, 48))
    sb = vis.surface_points(ball, spacing_mm=1.0)
    assert not cnc.stock_mask(ball, sb).any()


def test_inner_radius_of_an_l_and_a_slot() -> None:
    """An L plate (sharp inner corner) has inner radius 0. A 30 x 20 plate with a through slot 4 wide with round ends
    (a stadium) has inner radius 2 (the largest tool that fits), within the 0.5 % of the polygon ends."""
    l_shape = m3d.CrossSection([[(0, 0), (20, 0), (20, 5), (5, 5), (5, 20), (0, 20)]])
    stacks = cnc.setup_stacks(_mesh(m3d.Manifold.extrude(l_shape, 5.0)), cnc.parse_setups(["-z"]))
    assert cnc.inner_radius(stacks)[0] == 0.0
    slot = m3d.CrossSection.square((10, 4), center=True) + m3d.CrossSection.circle(2.0, 64).translate((5, 0))
    slot = slot + m3d.CrossSection.circle(2.0, 64).translate((-5, 0))
    plate = m3d.CrossSection.square((30, 20), center=True) - slot
    stacks = cnc.setup_stacks(_mesh(m3d.Manifold.extrude(plate, 5.0)), cnc.parse_setups(["-z"]))
    r, bracket = cnc.inner_radius(stacks)
    assert r == pytest.approx(2.0 * math.cos(math.pi / 64), rel=5e-3) and bracket <= 1e-3 * r + 1e-4


def test_pockets_skip_round_holes() -> None:
    """A 40 x 20 x 20 block with a 6 x 6 pocket 12 deep and a round blind hole d 6 x 15: one pocket, ratio 12 / 6 = 2
    (exact: the floor and rim are critical heights); the round hole is drilled, not a pocket."""
    block = m3d.Manifold.cube((40, 20, 20)).translate((-20, -10, 0))
    pocket = m3d.Manifold.cube((6, 6, 13)).translate((-13, -3, 8))
    hole = m3d.Manifold.cylinder(16, 3, 3, 64).translate((10, 0, 5))
    stacks = cnc.setup_stacks(_mesh(block - pocket - hole), cnc.parse_setups(["-z"]))
    found = cnc.pockets(stacks)
    assert len(found) == 1
    assert found[0].depth_mm == pytest.approx(12.0) and found[0].width_mm == pytest.approx(6.0, abs=1e-3)
    assert found[0].at == pytest.approx((-10.0, 0.0, 8.0))

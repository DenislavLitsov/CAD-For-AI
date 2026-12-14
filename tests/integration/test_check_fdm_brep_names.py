"""Integration: check.fdm findings on a tessellated B-rep carry the B-rep's face names (8.11, 2.6)."""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.brep]


def test_overhang_names_the_chamfer_face(ws: object) -> None:
    """fixture:chamfer_block (B-rep) flaring 50 deg from vertical: one FDM_OVERHANG place on the B-rep face named
    chamfer_block.chamfer (the cone), not on the bottom or the axis; the 45 deg chamfer raises none."""
    from cad_for_ai.testing import call

    steep = call("check.fdm", model="fixture:chamfer_block:angle_deg=40,kernel=brep")
    over = [f for f in steep.findings if f.code == "FDM_OVERHANG"]
    assert [f.ref for f in over] == ["chamfer_block.chamfer"]
    ok = call("check.fdm", model="fixture:chamfer_block:kernel=brep")
    assert not [f for f in ok.findings if f.code == "FDM_OVERHANG"]

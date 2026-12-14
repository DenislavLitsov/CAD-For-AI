"""Shared models for cross-package tests."""

import pytest


@pytest.fixture
def sparse_core() -> dict[str, str]:
    """Isolate check.fdm's two-wall plus sparse-core model.

    The generic Orca preset turns cores below 15 mm² solid and anchors grid lines to the wall.
    Neither extra deposition is part of the analytic prediction.
    """
    return {"minimum_sparse_infill_area": "0", "infill_anchor": "0", "infill_anchor_max": "0"}


@pytest.fixture
def neck_volume(ws: object) -> str:
    """The straight section of fixture:neck, matching the 64-gon used in check.fdm's prediction.

    A face zone on neck.wall includes material within 4 mm of the wall in every direction.
    That is the intended modifier, but its worst layer can be in the base or the head.
    """
    from cad_for_ai.testing import envelope

    zone = envelope("model.transform", model="fixture:cylinder:r_mm=2.8,h_mm=6,segments=64", translate_mm=[0, 0, 4])
    assert zone["ok"], zone.get("error")
    return zone["models"]["out"]

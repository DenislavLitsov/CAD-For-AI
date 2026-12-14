"""Calibrated and generic printer fit settings."""

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, profile


def test_joints() -> None:
    for key, value in {
        "sliding": 0.25,
        "running": 0.3,
        "press": -0.05,
        "snap": 0.1,
        "pip_radial": 0.35,
        "pip_face": 0.45,
        "pip_bridge": 0.6,
    }.items():
        result = call("fit.print_clearance", joint=key)
        assert result.data == {"clearance_mm": value, "source": f"printer:fdm_generic_0.4 fit.{key}_mm"}


def test_override() -> None:
    for clearance in [0.41, 0.29]:
        with profile("printer", "calibrated", {"fit": {"sliding_mm": clearance}}) as printer:
            assert call("fit.print_clearance", printer=printer).data["clearance_mm"] == clearance
            with pytest.raises(CadError) as err:
                call("fit.print_clearance", printer=printer, joint="running")
            assert err.value.code == "E_PROFILE_INVALID"
    with pytest.raises(CadError) as err:
        call("fit.print_clearance", printer="material:pla")
    assert err.value.code == "E_PROFILE_INVALID"

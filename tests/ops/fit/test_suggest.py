"""Suggested fit pairs can be checked directly with the ISO lookup."""

from cad_for_ai.testing import call


def test_sliding() -> None:
    rows = call("fit.suggest", nominal_mm=25, purpose="sliding").data["rows"]["rows"]
    assert rows[0] == ["H7/g6", 0.007, 0.041]
    assert rows[1] == ["G7/h6", 0.007, 0.041]


def test_pairs() -> None:
    for purpose in ("running", "sliding", "locational_clearance", "locational_transition", "press", "shrink"):
        for d in (1, 25, 500):
            data = call("fit.suggest", nominal_mm=d, purpose=purpose).data
            assert data["count"] == len(data["rows"]["rows"]) >= 1
            for fit, low, high in data["rows"]["rows"]:
                hole, shaft = fit.split("/")
                lookup = call("fit.iso286", nominal_mm=d, hole=hole, shaft=shaft).data
                assert (low, high) == (lookup["clearance_min_mm"], lookup["clearance_max_mm"])

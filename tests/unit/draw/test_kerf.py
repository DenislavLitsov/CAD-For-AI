"""Unit tests of lib/draw/kerf.py: open-contour detection and layer replacement."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.draw.kerf import check_closed, open_ends, replace_layer


def test_open_ends_of_chains() -> None:
    """A closed triangle of lines has no open end; an arc of 90 deg alone has two; a closed polyline none."""
    tri = [
        {"type": "line", "p0": [0, 0], "p1": [1, 0]},
        {"type": "line", "p0": [1, 0], "p1": [0, 1]},
        {"type": "line", "p0": [0, 1], "p1": [0, 0]},
    ]
    assert open_ends(tri) == []
    arc = [{"type": "arc", "c": [0, 0], "r": 1, "a0_deg": 0, "a1_deg": 90}]
    assert len(open_ends(arc)) == 2
    assert open_ends([{"type": "polyline", "pts": [[0, 0], [1, 0], [1, 1]], "closed": True}]) == []
    check_closed(tri, "CUT")
    with pytest.raises(CadError) as err:
        check_closed(tri[:2], "CUT")
    assert err.value.code == "E_GEOM_EMPTY" and "2 open ends" in err.value.msg


def test_replace_layer() -> None:
    """Only the named layer changes."""
    layers = {"CUT": [{"id": "e0", "type": "point", "p": [0, 0]}], "TEXT": []}
    out = replace_layer(layers, "CUT", [])
    assert out == {"CUT": [], "TEXT": []} and layers["CUT"]

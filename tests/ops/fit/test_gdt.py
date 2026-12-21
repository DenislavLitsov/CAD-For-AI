import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call


def test_position_radius():
    links = [
        {"name": "plate", "nominal_mm": 10, "plus_mm": 0.2, "minus_mm": 0.1},
        {"name": "gap", "nominal_mm": 3, "plus_mm": 0.1, "minus_mm": 0.3, "dir": -1},
        {"name": "pin", "position_d_mm": "0.4 mm"},
    ]
    d = call("fit.gdt_stack", chain=links).data
    assert (d["nominal_mm"], d["min_mm"], d["max_mm"]) == pytest.approx((7, 6.6, 7.7))
    assert d["zones"]["rows"] == [["pin", 0.4, 0.2]]
    assert sum(row[1] for row in d["contributions"]["rows"]) == pytest.approx(100)
    rss = call("fit.gdt_stack", chain=links, method="rss").data
    assert rss["max_mm"] == pytest.approx(7.15 + math.sqrt(0.15**2 + 0.2**2 + 0.2**2))
    assert rss["range_mm"] == pytest.approx(6 * rss["std_mm"])
    assert call("fit.gdt_stack", chain=links[:2]).data["zones"]["rows"] == []


@pytest.mark.parametrize(
    "chain",
    [
        [],
        [{"position_d_mm": -1}],
        [{"position_d_mm": 2, "nominal_mm": 5}],
        [{"position_d_mm": True}],
        [{"position_d_mm": 0.2, "mmc": True}],
    ],
)
def test_invalid_zone(chain):
    with pytest.raises(CadError) as err:
        call("fit.gdt_stack", chain=chain)
    assert err.value.code.startswith("E_PARAM")

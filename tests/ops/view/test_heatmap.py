"""Project original measurement samples and guard their model revision."""

import json

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope


def block(h):
    return envelope("mesh.primitive", shape="box", size_mm=[22, 18, h], save_as="case")["models"]["out"]


@pytest.mark.parametrize("keep", [True, False])
def test_replay(ws, keep):
    before = block(8)
    ref = envelope("measure.thickness", model="case", sample_file=keep, samples=2000)["id"]
    newest = block(12)
    with pytest.raises(CadError) as err:
        call("view.heatmap", model=newest, metric=ref)
    assert err.value.code == "E_PARAM_CONFLICT"
    r = call("view.heatmap", model=before, metric=ref)
    assert r.data["remeasured"] == (not keep)
    assert r.data["value_min"] == pytest.approx(8) and r.data["sample_max"] == pytest.approx(22)
    assert r.data["units"] == "mm" and "measure.thickness" in r.data["text"]
    data = json.loads((ws.root / r.files["grid"]).read_text())
    assert data["source_hash"] == ws.load(before).version_hash()
    items = [v for row in data["values_mm"] for v in row if v is not None]
    assert min(items) == r.data["value_min"] and max(items) == r.data["value_max"]
    assert call("view.heatmap", model=before, metric=ref, reduction="max").data["value_max"] == pytest.approx(22)


def test_deviation():
    m = block(8)
    # The mesh is centered (-4..4 along Z). The fixture stands on Z=0 and reaches 12.
    args = {"b": "fixture:box:x_mm=22,y_mm=18,z_mm=12", "samples": 500}
    case = envelope("measure.deviation", a=m, **args)["id"]
    for view in ("top", "front", "right", "left", "bottom", "back"):
        overlay = call("view.heatmap", model=m, metric=case, view=view, width=22)
        d = overlay.data
        assert d["reduction"] == "max_abs" and d["value_max"] == pytest.approx(8)
        assert all(len(line.split("|")[1]) <= 22 for line in d["text"].splitlines()[3:])
    inline = call("view.heatmap", model=m, metric={"op": "measure.deviation", "with": args})
    assert inline.data["value_max"] == pytest.approx(8)


@pytest.mark.parametrize(
    "metric",
    [
        {"op": "ws.gc"},
        {"op": "measure.thickness", "with": {"model": "elsewhere"}},
        {"op": "model.script"},
        {"op": "measure.mass"},
        {},
    ],
)
def test_reject_steps(metric):
    e = envelope("view.heatmap", model="fixture:cube", metric=metric)
    assert not e["ok"] and e["error"]["code"] in {"E_PARAM_CONFLICT", "E_PARAM_RANGE", "E_PARAM_TYPE"}

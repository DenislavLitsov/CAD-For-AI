"""An element remains placed relative to the building and storey it belongs to."""

from pathlib import Path

import numpy as np
import pytest

from cad_for_ai.testing import call, envelope

pytest.importorskip("ifcopenshell")

WALL = (Path(__file__).resolve().parents[2] / "data/io/ifc_wall.ifc").read_text(encoding="utf-8")


def store(ws, text):
    (ws.root / "model.ifc").write_text(text, encoding="utf-8")
    return "model.ifc"


def test_import(ws):
    path = store(ws, WALL)
    r = call("io.ifc", path=path)
    assert r.data["elements"] == r.data["storeys"] == 1
    assert r.data["volume_mm3"] == pytest.approx(5e8)
    assert r.data["skipped"]["rows"] == []
    key, kind, guid, name, floor, tris, volume = r.data["parts"]["rows"][0]
    assert name == "Wall 1000 x 200 x 2500"
    assert kind == "IfcWall" and floor == "Ground floor" and tris == 12 and volume == pytest.approx(5e8)
    assert r.models["out"].part_model(key).meta["ifc_id"] == guid
    other = call("io.read", path=path)
    assert other.data["kind"] == "asm" and other.data["format"] == "ifc"
    assert np.asarray(other.models["out"].bbox()) == pytest.approx(np.array([[0, 0, 0], [1000, 200, 2500]]))
    override = envelope("io.ifc", path=path, units="cm")
    assert override["data"]["volume_mm3"] == pytest.approx(5e11)
    assert any(w["code"] == "W_UNITS_ASSUMED" for w in override["warn"])
    assert envelope("io.ifc", path=path, units="unknown")["error"]["code"] == "E_PARAM_RANGE"


def test_placement(ws):
    text = WALL.replace(
        "#41=IFCLOCALPLACEMENT(#31,#12);",
        """#42=IFCCARTESIANPOINT((150.,300.,4500.));
#43=IFCAXIS2PLACEMENT3D(#42,#9,#10);
#41=IFCLOCALPLACEMENT(#31,#43);""",
    )
    path = store(ws, text)
    asm = call("io.ifc", path=path).models["out"]
    assert np.asarray(asm.bbox()) == pytest.approx(np.array([[150, 300, 4500], [1150, 500, 7000]]))
    assert np.asarray(asm.part_model("wall_60").bbox()) == pytest.approx(np.array([[0, 0, 0], [1000, 200, 2500]]))
    assert asm.placements["wall_60"][:3, 3] == pytest.approx([150, 300, 4500])
    small = call("arch.scale_for_print", model=asm, scale_ratio=0.01, min_wall_mm=2.4)
    assert small.data["min_wall_mm"] == pytest.approx(2.4)
    assert np.asarray(small.models["out"].bbox()) == pytest.approx(np.array([[1.5, 2.8, 45], [11.5, 5.2, 70]]))


def test_partial_is_visible(ws):
    text = WALL.replace(
        "#80=IFCREL",
        """#75=IFCWALL('2cT5ewbiv5ROA6XdjIyQhD',$,'Missing body',$,$,#61,$,$,.STANDARD.);
#80=IFCREL""",
    )
    r = envelope("io.ifc", path=store(ws, text))
    assert r["ok"] and r["verdict"] == "incomplete"
    assert r["data"]["elements"] == 1 and r["data"]["skipped"]["rows"][0][0] == "wall_75"
    assert any(w["code"] == "W_ATTRIBUTES_LOST" for w in r["warn"])


def test_invalid_ifc(ws):
    assert envelope("io.ifc", path=store(ws, "not an IFC file"))["error"]["code"] == "E_MODEL_LOAD"
    assert envelope("io.ifc", path="missing.ifc")["error"]["code"] == "E_REF_NOT_FOUND"

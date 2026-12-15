"""Exercise every bundled nominal thread pitch and screw entry on actual solids."""

from __future__ import annotations

import json
import math
from importlib.resources import files

import numpy as np
import pytest

from cad_for_ai import call
from cad_for_ai.core.execute import in_process

pytestmark = pytest.mark.integration


def entries(name):
    table = json.loads(files("cad_for_ai").joinpath("data", "std", name.lower() + ".json").read_text("utf-8"))
    return [dict(zip(table["cols"], row, strict=True)) for row in table["rows"]]


def test_all_listed_thread_pitches_and_effective_diameters(ws):
    with in_process():
        seen = set()
        for row in entries("iso261"):
            d = row["d_mm"]
            for pitch in [row["pitch_mm"], *row["fine_mm"]]:
                spec = f"{row['size']}x{pitch:g}"
                assert spec not in seen
                seen.add(spec)
                reply = call("std.thread", workspace=ws.root, spec=spec, length_mm=1.25 * pitch)
                assert reply.ok, (spec, reply.error)
                data = reply.unwrap().data
                assert data["turns"] == pytest.approx(1.25)
                model = reply.model()
                v, t, labels = model.arrays()
                lateral = next(model.names.ids(n) for n in model.names.names() if n.endswith(".thread"))
                vertices = v[np.unique(t[np.isin(labels, lateral)])]
                radii = np.linalg.norm(vertices[:, :2], axis=1)
                assert 2 * max(radii) == pytest.approx(d, abs=1e-8)
                assert 2 * min(radii) == pytest.approx(d - 17 * math.sqrt(3) * pitch / 24, abs=1e-8)
                assert model.bodies() == 1 and model.volume_mm3() > 0
                assert np.ptp(v[:, 2]) == pytest.approx(1.25 * pitch)
        assert len(seen) >= 76


@pytest.mark.parametrize("table", ["ISO4762", "ISO4017", "ISO7380", "ISO10642"])
def test_screw_series_and_tensile_area_agree_with_the_bolt_calculator(ws, table):
    with in_process():
        rows = entries(table)
        assert rows
        for row in rows:
            length = 40
            screw = call(
                "std.screw", workspace=ws.root, standard=table, size=row["size"], length_mm=length, kernel="mesh"
            )
            assert screw.ok, (row["size"], screw.error)
            data = screw.unwrap().data
            model = screw.model()
            lo, hi = model.bbox()
            height = row["head_h_mm"]
            expected = length + (0 if table == "ISO10642" else height)
            assert data["overall_length_mm"] == pytest.approx(expected)
            assert data["plain_length_mm"] + data["thread_length_mm"] + height == pytest.approx(expected)
            assert lo[2] == pytest.approx(0, abs=1e-6) and hi[2] == pytest.approx(expected, abs=1e-6)
            assert model.bodies() == 1
            tag = model.tags["thread_1"]
            v, t, labels = model.arrays()
            threaded = v[np.unique(t[np.isin(labels, model.names.ids(tag))]), 2]
            assert min(threaded) == pytest.approx(0, abs=1e-7)
            assert max(threaded) == pytest.approx(data["thread_length_mm"], abs=1e-7)
            area = call("calc.bolt", size=row["size"], preload_n=0, workspace=ws.root).unwrap().data["stress_area_mm2"]
            assert data["stress_area_mm2"] == pytest.approx(area, rel=1e-10)


@pytest.mark.brep
@pytest.mark.parametrize(
    ("op", "params", "length"),
    [
        ("std.spring", {"wire_d_mm": 0.25, "mean_d_mm": 1.5, "free_length_mm": 2.0625, "active_coils": 2.25}, 2.0625),
        ("std.screw", {"size": "M6", "length_mm": 60}, 66),
        ("std.thread", {"spec": "M6", "length_mm": 2.375}, 2.375),
        ("std.gear", {"teeth": 18, "module_mm": 1.0, "bore_mm": 4, "width_mm": 3}, 3),
    ],
)
def test_standard_part_keeps_its_length_after_step_export(ws, op, params, length):
    with in_process():
        result = call(op, workspace=ws.root, **params, kernel="brep", save_as="nominal")
        assert result.ok, result.error
        ref = result.models["out"]
        call("io.write", model=ref, path="candidate.step", sidecar=False, workspace=ws.root).unwrap()
        loaded = call("io.read", path="candidate.step", save_as="reopened", workspace=ws.root)
        assert loaded.ok, loaded.error
        info = [call("measure.summary", model=m, workspace=ws.root).unwrap().data for m in (ref, loaded.models["out"])]
        for row in info:
            assert row["bodies"] == 1 and row["watertight"]
            assert row["size_mm"][2] == pytest.approx(length, abs=0.0002)
        assert info[1]["volume_mm3"] == pytest.approx(info[0]["volume_mm3"], rel=1e-4)

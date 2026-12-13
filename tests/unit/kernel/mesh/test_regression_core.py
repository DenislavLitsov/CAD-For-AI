"""The WP-core regression cases R-core-0001 (clockwise outlines), R-core-0002 (slivers and body counts) and
R-core-0003 (no dropped layers): the case files are well formed, and each case is exercised now at kernel level
(the generic case runner of tests/regression/test_cases.py, WP-plugins, runs their ops after merge).

Closed forms: a 10 x 10 square has area 100 and extruded 10 mm volume 1000; a 0.1 x 0.1 x 0.01 chip is 1e-4 mm3;
a 1 mm cube is 1 mm3 (not a sliver); a model H mm high at 0.2 mm layers has ceil(H / 0.2) layers: 100 for 20 mm,
101 for 20.1 mm and 1 for 0.1 mm, every one of them with material (a 10 x 10 box: 100 mm2 each); fixture:prism with
n = 8192 has 4n = 32768 triangles (two fans from the cap centres and the 2n wall triangles).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path

import manifold3d as m3
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel import guards
from cad_for_ai.kernel.layers import LayerPlan, layer_sections
from cad_for_ai.kernel.mesh import MeshModel

CASES = Path(__file__).resolve().parents[3] / "regression" / "cases"
FILES = ("R-core-0001", "R-core-0002", "R-core-0003")
OP_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*){1,2}$")
CW = np.array([[0.0, 0.0], [0.0, 10.0], [10.0, 10.0], [10.0, 0.0]])


def load(name: str) -> dict:
    return json.loads((CASES / f"{name}.json").read_text(encoding="utf-8"))


def box(feature: str, size: tuple[float, float, float], at: tuple[float, float, float]) -> MeshModel:
    return MeshModel.from_manifold(m3.Manifold.cube(size, True).translate(at), feature=feature, roles_by_normal=True)


@pytest.mark.parametrize("name", FILES)
def test_case_files_are_well_formed(name: str) -> None:
    raw = (CASES / f"{name}.json").read_bytes()
    assert raw.isascii()
    doc = json.loads(raw)
    assert doc["cadforai"] == 1
    assert set(doc) == {"cadforai", "cases"}
    ids = [c["id"] for c in doc["cases"]]
    assert len(ids) == len(set(ids)) >= 2
    for case in doc["cases"]:
        assert set(case) == {"id", "title", "op", "with", "assert", "near_policy", "source"}
        assert case["id"].startswith(name + "-")
        assert OP_RE.match(case["op"])
        assert isinstance(case["with"], dict) and case["with"]
        assert case["assert"] and all(isinstance(a, str) and a for a in case["assert"])
        assert case["near_policy"] == "fail"
        assert len(case["title"]) <= 160 and case["source"]
        for step in case["with"].get("steps", {}).values():
            assert OP_RE.match(step["op"])


def _r_core_0001_cw() -> None:
    assert m3.CrossSection([CW]).area() == 0.0  # the positive fill rule would lose it
    assert guards.section([CW]).area() == pytest.approx(100.0, abs=1e-3)


def _r_core_0001_ccw() -> None:
    assert guards.section([CW[::-1]]).area() == pytest.approx(100.0, abs=1e-3)


def _r_core_0001_extrude() -> None:
    solid = MeshModel.from_manifold(m3.Manifold.extrude(guards.section([CW]), 10.0), feature="solid")
    assert solid.volume_mm3() == pytest.approx(1000.0, abs=1e-3)


def _r_core_0002_sliver() -> None:
    big = box("big", (10.0, 10.0, 10.0), (0.0, 0.0, 0.0))
    far = box("chip", (0.1, 0.1, 0.01), (20.0, 0.0, 0.0))
    with guards.collect_warnings() as warned:
        joined = big.boolean(far, "union", feature="join")
    assert [w["code"] for w in warned] == ["W_SLIVERS_REMOVED"]
    assert warned[0]["count"] == 1 and warned[0]["volume_mm3"] == pytest.approx(1e-4)
    assert joined.bodies() == 1
    assert joined.volume_mm3() == pytest.approx(1000.0, abs=1e-3)
    # the error paths of the same guard: a body-count mismatch and an empty result with its hint
    with pytest.raises(CadError) as bodies:
        big.boolean(box("other", (10.0, 10.0, 10.0), (20.0, 0.0, 0.0)), "union", feature="join", expect_bodies=1)
    assert bodies.value.code == "E_GEOM_BODIES"
    with pytest.raises(CadError) as empty:
        big.boolean(box("other", (10.0, 10.0, 10.0), (20.0, 0.0, 0.0)), "intersect", feature="meet")
    assert empty.value.code == "E_GEOM_EMPTY"
    assert "clockwise" in (empty.value.fix or "") and "overlap" in (empty.value.fix or "")


def _r_core_0002_bodies() -> None:
    """fixture:two_boxes:gap_mm=2 (10 mm cubes at x <= -1 and x >= 1, z 0..10) and fixture:cube:size_mm=1."""
    a = box("box_a", (10.0, 10.0, 10.0), (-6.0, 0.0, 5.0))
    b = box("box_b", (10.0, 10.0, 10.0), (6.0, 0.0, 5.0))
    cube = box("cube", (1.0, 1.0, 1.0), (0.0, 0.0, 0.5))
    with guards.collect_warnings() as warned:
        out = a.boolean([b, cube], "union", feature="join", expect_bodies=3)
    assert warned == []
    assert out.bodies() == 3
    assert out.volume_mm3() == pytest.approx(2001.0, abs=1e-9)


def _sliced_layers(model: MeshModel) -> int:
    sections = layer_sections(model, LayerPlan.from_profile({"layer_mm": 0.2, "first_layer_mm": 0.2}))  # type: ignore[arg-type]
    assert not any(cs.is_empty() for cs in sections)
    return len(sections)


def _r_core_0003_prism() -> None:
    from cad_for_ai.kernel.fixtures import get_fixture

    prism, _ = get_fixture("prism", n=8192)
    assert prism.tris() == 4 * 8192 == 32768  # type: ignore[attr-defined]
    assert _sliced_layers(prism) == 100  # type: ignore[arg-type]


def _r_core_0003_sphere() -> None:
    ball = MeshModel.from_manifold(m3.Manifold.sphere(10.0, 256).translate((0.0, 0.0, 10.0)), feature="ball")
    assert ball.tris() == 32768
    assert _sliced_layers(ball) == 100


def _slab(height: float) -> MeshModel:
    return MeshModel.from_manifold(m3.Manifold.cube((10.0, 10.0, height)), feature="slab")


def _r_core_0003_top() -> None:
    sections = layer_sections(_slab(20.1), LayerPlan())
    assert len(sections) == 101
    assert all(cs.area() == pytest.approx(100.0, rel=1e-12) for cs in sections)


def _r_core_0003_plate() -> None:
    sections = layer_sections(_slab(0.1), LayerPlan())
    assert len(sections) == 1
    assert sections[0].area() == pytest.approx(100.0, rel=1e-12)


REPRODUCTIONS: dict[str, Callable[[], None]] = {
    "R-core-0001-cw": _r_core_0001_cw,
    "R-core-0001-ccw": _r_core_0001_ccw,
    "R-core-0001-extrude": _r_core_0001_extrude,
    "R-core-0002-sliver": _r_core_0002_sliver,
    "R-core-0002-bodies": _r_core_0002_bodies,
    "R-core-0003-prism": _r_core_0003_prism,
    "R-core-0003-sphere": _r_core_0003_sphere,
    "R-core-0003-top": _r_core_0003_top,
    "R-core-0003-plate": _r_core_0003_plate,
}


def test_every_case_has_a_kernel_reproduction() -> None:
    ids = {c["id"] for name in FILES for c in load(name)["cases"]}
    assert ids == set(REPRODUCTIONS)


@pytest.mark.parametrize("case_id", sorted(REPRODUCTIONS))
def test_case_holds_at_kernel_level(case_id: str) -> None:
    REPRODUCTIONS[case_id]()


def _fixture_refs(value: object) -> list[str]:
    if isinstance(value, str):
        return [value] if value.startswith("fixture:") else []
    if isinstance(value, dict):
        return [r for v in value.values() for r in _fixture_refs(v)]
    if isinstance(value, list):
        return [r for v in value for r in _fixture_refs(v)]
    return []


@pytest.mark.parametrize("name", FILES)
def test_fixture_refs_of_the_cases_build(name: str) -> None:
    """Every fixture ref in the cases builds (kernel.fixtures); check.fdm cases slice to the layer count their
    "layers == N" assertion states, every layer with material."""
    from cad_for_ai.kernel.fixtures import get_fixture

    for case in load(name)["cases"]:
        for ref in _fixture_refs(case["with"]):
            _, fname, *rest = ref.split(":")
            params = dict(kv.split("=", 1) for kv in rest[0].split(",")) if rest else {}
            try:
                model, _ = get_fixture(fname, **params)
            except NotImplementedError:
                pytest.skip("kernel.fixtures is not implemented yet")
            if case["op"] == "check.fdm":
                (want,) = [int(a.split("==")[1]) for a in case["assert"] if a.startswith("layers ==")]
                assert _sliced_layers(model) == want, case["id"]  # type: ignore[arg-type]
        if case["id"] == "R-core-0002-bodies":
            a, _ = get_fixture("two_boxes", gap_mm="2")
            b, _ = get_fixture("cube", size_mm="1")
            out = a.boolean(b, "union", feature="join", expect_bodies=3)  # type: ignore[attr-defined]
            assert out.volume_mm3() == pytest.approx(2001.0, abs=1e-9)

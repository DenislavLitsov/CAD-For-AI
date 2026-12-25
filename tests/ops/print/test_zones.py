"""Acceptance tests of print.zones (section 8.6). check.fdm is stubbed (another package's op)."""

from __future__ import annotations

from typing import Any

import manifold3d
import numpy as np
import pytest

import cad_for_ai as cad
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Finding, Result
from cad_for_ai.kernel.model import Intent
from cad_for_ai.lib.pip.zones import ICO_INRADIUS
from cad_for_ai.testing import approx, call, envelope, fixture_model, stub_op

N, R, Z0, Z1 = 64, 2.8, 4.0, 10.0  # fixture:neck: a 64-gon neck of radius 2.8 from z 4 (base top) to z 10


def _neck_solid() -> manifold3d.Manifold:
    """The neck itself: the 64-gon prism r 2.8, z 4..10, same phase as the fixture (vertex 0 at angle 0)."""
    return manifold3d.Manifold.cylinder(Z1 - Z0, R, R, N).translate((0.0, 0.0, Z0))


def _material_near_the_wall(reach: float, count: int = 20000) -> np.ndarray:
    """Points of fixture:neck's material within `reach` of the neck wall (what gcode.coverage counts for a solid
    zone on neck.wall): random points inside the model whose distance to the wall, a cylinder r 2.8 over z 4..10
    (the 64-gon lies within 0.0034 of it), is at most reach - 0.01."""
    neck, _ = fixture_model("neck")
    rng = np.random.default_rng(7)
    lo, hi = (np.asarray(v) for v in neck.bbox())
    p = lo + rng.random((count, 3)) * (hi - lo)
    p = p[neck.winding(p) != 0]
    rho = np.hypot(p[:, 0], p[:, 1])
    dz = np.maximum(np.maximum(Z0 - p[:, 2], p[:, 2] - Z1), 0.0)
    dist = np.hypot(rho - R, dz)
    return p[dist <= reach - 0.01]


def _sparse_core(**over: Any) -> Finding:
    """What check.fdm reports for the neck at 2 walls and 15 % infill (fill 0.597 < 0.9): the flagged layers' mids
    4.1 .. 9.9, worst spot on the axis, the face nearest to it, and the solid_zone fix along the neck axis."""
    data = {
        "code": "FDM_SPARSE_CORE",
        "sev": "warn",
        "at": (0.0, 0.0, 7.0),
        "extent": (0.0, 0.0, 4.1, 0.0, 0.0, 9.9),
        "count": 30,
        "size": 11.3,
        "value": 0.597,
        "limit": 0.9,
        "unit": "ratio",
        "z_mm": (4.1, 9.9),
        "ref": "neck.wall",
        "fix": {
            "op": "model.intent",
            "with": {
                "kind": "solid_zone",
                "targets": ["neck.wall"],
                "params": {"direction": [0.0, 0.0, 1.0], "reach_mm": 4.0, "min_fill_ratio": 0.9},
            },
        },
    }
    data.update(over)
    return Finding(**data)  # type: ignore[arg-type]


def test_intent_zone_on_the_neck(ws: Any) -> None:
    """A solid_zone intent on neck.wall (direction +z, the default reach 4): one zone named after the intent, saved
    as neck-zone_neck_solid; it contains the neck (difference volume 0) and all of the model's material within 4 mm of
    the wall (what gcode.coverage measures for the intent), reaching (4 + 0.15) / ICO_INRADIUS beyond the wall along
    the axis; its in-plane infill angle is null (vertical load) and it carries the direction in meta; the model keeps
    its intents (the zone's carry warning is shown resolved)."""
    neck, _ = fixture_model("neck")
    tagged = neck.evolve(
        intents=(Intent("neck_solid", "solid_zone", ("neck.wall",), {"direction": [0, 0, 1], "min_fill_ratio": 0.9}),)
    )
    cad.save(tagged, "neck")
    env = envelope("print.zones", model="neck")
    assert env["models"] == {"zone_neck_solid": "neck-zone_neck_solid@v1"}
    assert "intent lost" not in env["summary"]
    res = call("print.zones", model="neck")
    zone = res.models["zone_neck_solid"]
    (row,) = res.data["zones"]["rows"]
    assert row[:3] == ["neck_solid", "solid", None] and row[3] == approx(zone.volume_mm3())
    assert (_neck_solid() - zone.manifold).volume() == approx(0.0, abs=1e-9)
    near = _material_near_the_wall(4.0)
    assert len(near) > 1000 and bool(np.all(zone.winding(near) != 0))
    lo, hi = zone.bbox()
    g = 4.15 / ICO_INRADIUS
    assert (lo[2], hi[2]) == (approx(Z0 - g, abs=1e-6), approx(Z1 + g, abs=1e-6))
    assert zone.meta["zone"]["direction"] == [0.0, 0.0, 1.0]
    assert zone.names.names() == ["neck_solid.zone"]


def test_auto_zone_from_a_sparse_core_finding() -> None:
    """source=auto with check.fdm stubbed to one FDM_SPARSE_CORE finding on the neck fixture: one solid zone whose
    direction is the neck axis (+z, from the finding's fix; xy angle null); it is built from the flagged layers'
    sections (z 4.0 .. 10.0: the layers with mids 4.1 .. 9.9 span 4.0..4.2 ... 9.8..10.0), so it contains the neck,
    grown by the fix's reach 4 (grow 0): z from 4 - 4 / ICO_INRADIUS to 10 + 4 / ICO_INRADIUS, holding the material
    within 4 mm of the neck. check.fdm is called once with the model and the printer."""

    def fdm(**params: Any) -> Result:
        return Result(data={}, findings=[_sparse_core()])

    with stub_op("check.fdm", fn=fdm) as calls:
        res = call("print.zones", model="fixture:neck", source="auto", grow_mm=0)
    assert len(calls) == 1 and calls[0]["model"] == "fixture:neck" and calls[0]["printer"] == "printer:fdm_generic_0.4"
    (row,) = res.data["zones"]["rows"]
    assert row[0] == "neck_wall" and row[1] == "solid" and row[2] is None
    zone = res.models["zone_neck_wall"]
    assert zone.meta["zone"]["direction"] == [0.0, 0.0, 1.0] and zone.meta["zone"]["reach_mm"] == 4.0
    assert (_neck_solid() - zone.manifold).volume() == approx(0.0, abs=1e-9)
    lo, hi = zone.bbox()
    g = 4.0 / ICO_INRADIUS
    assert (lo[2], hi[2]) == (approx(Z0 - g, abs=1e-6), approx(Z1 + g, abs=1e-6))
    assert bool(np.all(zone.winding(_material_near_the_wall(4.0)) != 0))


def test_auto_zone_axis_from_the_extent() -> None:
    """A finding without a fix: the axis is the long side of its extent (z here), the name its face."""

    def fdm(**params: Any) -> Result:
        return Result(data={}, findings=[_sparse_core(fix=None)])

    with stub_op("check.fdm", fn=fdm):
        res = call("print.zones", model="fixture:neck", source="auto")
    zone = res.models["zone_neck_wall"]
    assert zone.meta["zone"]["direction"] == [0.0, 0.0, 1.0] and zone.meta["zone"]["reach_mm"] == 4.0


def test_tag_zones_and_groups() -> None:
    """source=tags: tags=['neck.wall'] with grow 0 and reach 2 (the op's example) spans x +-(2.8 + 2 / ICO_INRADIUS)
    and z 4 - 2 / ICO_INRADIUS .. 10 + 2 / ICO_INRADIUS (exact along the axes); faces(type=cyl) on
    fixture:plate_holes (4 separate d5 holes 20 mm apart through a 5 mm plate) makes one zone of four hulls, one per
    hole, not one hull spanning the plate."""
    res = call("print.zones", model="fixture:neck", source="tags", tags=["neck.wall"], reach_mm=2, grow_mm=0)
    (row,) = res.data["zones"]["rows"]
    lo, hi = res.models["zone_neck_wall"].bbox()
    g = 2.0 / ICO_INRADIUS
    ext = (approx(R + g, abs=1e-6), approx(Z0 - g, abs=1e-6), approx(Z1 + g, abs=1e-6))  # hull precision 1e-6 mm
    assert row[0] == "neck_wall" and (hi[0], lo[2], hi[2]) == ext
    holes = call(
        "print.zones", model="fixture:plate_holes", source="tags", tags=["faces(type=cyl)"], reach_mm=1, grow_mm=0
    )
    (row,) = holes.data["zones"]["rows"]
    zone = holes.models[f"zone_{row[0]}"]
    assert zone.bodies() == 4 and zone.volume_mm3() == approx(row[3])
    lo, hi = zone.bbox()
    assert hi[2] - lo[2] == approx(5.0 + 2.0 / ICO_INRADIUS, abs=1e-6)


def test_nothing_to_zone() -> None:
    """Negative controls: a model without solid_zone intents gives no zone and W_PRINT_NO_ZONES; source=tags
    without tags is E_PARAM_MISSING; an edge selector is E_PARAM_TYPE; check.fdm without sparse cores gives no zone
    and the warning; a repaired call (the tag given) makes its zone."""
    env = envelope("print.zones", model="fixture:neck")
    assert env["data"]["zones"]["rows"] == [] and env["warn"][0]["code"] == "W_PRINT_NO_ZONES"
    with pytest.raises(CadError) as info:
        call("print.zones", model="fixture:neck", source="tags")
    assert info.value.code == "E_PARAM_MISSING" and info.value.param == "tags"
    with pytest.raises(CadError) as info:
        call("print.zones", model="fixture:neck", source="tags", tags=["edges(type=circle)"])
    assert info.value.code == "E_PARAM_TYPE"
    with stub_op("check.fdm", fn=lambda **p: Result(data={}, findings=[])):
        quiet = envelope("print.zones", model="fixture:neck", source="auto")
    assert quiet["data"]["zones"]["rows"] == [] and quiet["warn"][0]["code"] == "W_PRINT_NO_ZONES"
    assert call("print.zones", model="fixture:neck", source="tags", tags=["neck.wall"]).models


def test_tags_need_source_tags() -> None:
    """tags are read only with source=tags: tags with the default source (intents) or with source=auto are
    E_PARAM_CONFLICT whose retry sets source=tags; a tag that names nothing is E_REF_NOT_FOUND naming the tags
    param. The envelope's accuracy is rounded up to two significant digits ((2 + 0.15) (1 / ICO_INRADIUS - 1) up)."""
    for source in ("intents", "auto"):
        with pytest.raises(CadError) as info:
            call("print.zones", model="fixture:neck", source=source, tags=["neck.wall"])
        assert info.value.code == "E_PARAM_CONFLICT" and info.value.retry == {"source": "tags"}
    with pytest.raises(CadError) as info:
        call("print.zones", model="fixture:neck", source="tags", tags=["neck.wal"])
    assert info.value.code == "E_REF_NOT_FOUND" and info.value.param == "tags"
    env = envelope("print.zones", model="fixture:neck", source="tags", tags=["neck.wall"], reach_mm=2)
    band = 2.15 * (1.0 / ICO_INRADIUS - 1.0)
    assert env["accuracy"]["abs_mm"] >= band and len(f"{env['accuracy']['abs_mm']:g}") <= 5


def test_zone_direction_from_a_horizontal_intent() -> None:
    """A load along +y on the 10 mm cube's +x side (a flat 10 x 10 face): infill angle 90 deg; the flat face grown
    by reach 4 + grow 0.1 (exact along the axes, which the icosphere holds: g = 4.1 / ICO_INRADIUS) spans 10 + 2 g
    along y and z and 2 g across x."""
    cube, _ = fixture_model("cube")
    tagged = cube.evolve(intents=(Intent("bar", "solid_zone", ("cube.side[+x]",), {"direction": [0, 1, 0]}),))
    res = call("print.zones", model=tagged, grow_mm=0.1)
    (row,) = res.data["zones"]["rows"]
    assert row[2] == approx(90.0)
    lo, hi = res.models["zone_bar"].bbox()
    g = 4.1 / ICO_INRADIUS
    assert (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) == (approx(2 * g), approx(10 + 2 * g), approx(10 + 2 * g))


@pytest.mark.brep
def test_the_zone_of_a_named_face_of_an_exact_part(ws: Any) -> None:
    """A plate 50 x 24 x 4 with a post d 8 at x = 12 up to z = 14: the zone round the post's wall holds the post and reaches
    1.15 mm beyond it, whether the plate stands in front of the face or not. It was laid round the plate's side."""
    plate = fixture_model("box", x_mm=50, y_mm=24, z_mm=4, kernel="brep")[0]
    post = call("model.transform", model="fixture:cylinder:r_mm=4,h_mm=14,kernel=brep", translate_mm=[12, 0, 0])
    call("part.boolean", a=plate, b=post.models["out"], op="union", save_as="foot")
    cad.save(call("part.boolean", a=plate, b=post.models["out"], op="union").models["out"], "foot")
    reach = 1.15 / ICO_INRADIUS
    for front in ("", "foot::", "foot@v1::"):
        res = call("print.zones", model="foot", source="tags", tags=[f"{front}cylinder.wall"], reach_mm=1.0)
        assert [row[0] for row in res.data["zones"]["rows"]] == ["cylinder_wall"]  # called after the face
        lo, hi = res.models["zone_cylinder_wall"].bbox()
        assert (lo[0], hi[0], hi[2]) == approx((12 - 4 - reach, 12 + 4 + reach, 14 + reach), abs=0.02)
    cad.save(plate, "plate")
    with pytest.raises(CadError) as info:
        call("print.zones", model="foot", source="tags", tags=["cylinder.wall", "plate::box.top"], reach_mm=1.0)
    assert (info.value.code, info.value.param) == ("E_PARAM_CONFLICT", "tags")


@pytest.mark.brep
def test_the_zone_of_a_requirement_with_the_part_in_front(ws: Any) -> None:
    """A solid_zone that an older version stored with the name the part had then, on an exact part of another name."""
    neck = fixture_model("cylinder", r_mm=3, h_mm=12, kernel="brep")[0]
    zone = Intent("solid", "solid_zone", ("rod@v1::cylinder.bottom",), {"reach_mm": 1.0, "direction": [0, 0, 1]})
    cad.save(neck.evolve(intents=(zone,)), "axle")
    lo, hi = call("print.zones", model="axle").models["zone_solid"].bbox()
    assert hi[2] == approx(1.15 / ICO_INRADIUS, abs=0.02) and lo[2] < 0  # round the bottom at z = 0, not the wall
    # when rod is another part and nothing says that the axle was made from it, its bottom is not that of the axle
    cad.save(fixture_model("cylinder", r_mm=3, h_mm=20, kernel="brep")[0], "rod")
    with pytest.raises(CadError) as info:
        call("print.zones", model="axle", source="intents")
    assert info.value.code == "E_PARAM_CONFLICT" and "rod@v1" in info.value.msg and "axle@v1" in info.value.msg

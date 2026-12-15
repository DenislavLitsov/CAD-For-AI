"""Integration (after the merge): the generators gen.bracket and gen.enclosure composed from the real part.* ops,
std.hole_spec, measure.clearance and check.intent (section 8.6, work_packages.json WP-print "integration:")."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest

pytestmark = [pytest.mark.integration, pytest.mark.brep]


def _mesh(model: Any) -> Any:
    from cad_for_ai.kernel.convert import to_mesh

    return to_mesh(model, tol_mm=0.01, angle_deg=2.0)


def test_l_bracket_volume() -> None:
    """L bracket t3, legs 30/40, width 20, no holes, no fillet: V = 3 x 20 x (30 + 40 - 3) = 4020.000 mm3, as reported
    and as measured on its tessellation (planar faces: exact)."""
    from cad_for_ai.testing import approx, call

    res = call("gen.bracket", kind="L", thickness_mm=3, leg_a_mm=30, leg_b_mm=40, width_mm=20, holes=None, fillet_mm=0)
    assert res.data["volume_mm3"] == approx(4020.0, abs=1e-3) and res.data["holes"] == 0
    assert _mesh(res.models["out"]).volume_mm3() == approx(4020.0, abs=1e-3)


def test_bracket_fillet_and_holes() -> None:
    """The default L bracket: r2 fillet on the inner corner adds (1 - pi/4) 2^2 x 20 = 17.168 mm3; two M4 clearance
    holes (ISO 273 medium: d 4.5) through the 3 mm legs remove 2 x pi 2.25^2 x 3 = 95.426 mm3."""
    from cad_for_ai.testing import approx, call

    res = call("gen.bracket")
    expect = 4020.0 + (1 - math.pi / 4) * 4.0 * 20.0 - 2 * math.pi * 2.25**2 * 3.0
    assert res.data["holes"] == 2 and res.data["volume_mm3"] == approx(expect, abs=1e-2)


def test_brackets_with_a_stubbed_hole_spec(ws: Any) -> None:
    """The three brackets built by the real part ops, with std.hole_spec stubbed to M4 (clearance d 4.5) until WP-std
    lands: one body each, the holes inside their faces (1 mm round them, past the fillet). The default L bracket's
    volume is 4020 + (1 - pi/4) 2^2 x 20 (the r2 fillet) - 2 x pi 2.25^2 x 3 (two holes through the 3 mm legs)."""
    from cad_for_ai.testing import approx, call, stub_op

    with stub_op("std.hole_spec", returns={"diameter_mm": 4.5}):
        for kind, holes in (("L", 2), ("T", 3), ("corner", 4)):
            res = call("gen.bracket", kind=kind)
            assert res.data["holes"] == holes and len(res.models["out"].solid_faces()) == 1
            assert _mesh(res.models["out"]).bodies() == 1
            if kind == "L":
                expect = 4020.0 + (1 - math.pi / 4) * 4.0 * 20.0 - 2 * math.pi * 2.25**2 * 3.0
                assert res.data["volume_mm3"] == approx(expect, abs=1e-2)


def _closed(asm: Any) -> tuple[Any, Any]:
    base = _mesh(asm.part_model("base"))
    lid = _mesh(asm.part_model("lid")).transform(np.asarray(asm.placements["lid"]))
    return base, lid


def _intent_status(asm: Any, name: str) -> dict[str, str]:
    """check.intent on the saved assembly: intent id -> status."""
    import cad_for_ai as cad
    from cad_for_ai.testing import call

    ref = cad.save(asm, name)
    rows = call("check.intent", model=ref).data["intents"]
    return {r[0]: r[2] for r in rows["rows"]}


def test_enclosure_outer_and_lid_clearance(ws: Any) -> None:
    """Enclosure inner 50 x 30 x 20, wall 2 (screw lid, M3 posts through the real std.hole_spec): outer 54 x 34 x 24,
    the closed assembly spans exactly that and its lid does not cut into the base; every intent the generator wrote
    holds under check.intent: the lid clearance (enclosure1_clearance, 0.198 = the designed 0.2 less the measuring
    band) and the walls (enclosure1_min_wall, the 2 mm walls less 0.025)."""
    from cad_for_ai.testing import approx, call

    res = call("gen.enclosure", inner_mm=[50, 30, 20], wall_mm=2)
    assert res.data["outer_mm"] == [54.0, 34.0, 24.0]
    base, lid = _closed(res.models["out"])
    lo = np.minimum(base.bbox()[0], lid.bbox()[0])
    hi = np.maximum(base.bbox()[1], lid.bbox()[1])
    assert (hi - lo) == approx(np.array([54.0, 34.0, 24.0]), abs=1e-6)
    assert (base.manifold ^ lid.manifold).volume() == approx(0.0, abs=1e-6)
    status = _intent_status(res.models["out"], "box")
    assert status == {"enclosure1_clearance": "pass", "enclosure1_min_wall": "pass"}


def test_screw_enclosure_with_a_stubbed_hole_spec(ws: Any) -> None:
    """The screw lid built by the real part ops, with std.hole_spec stubbed to M3 (tap drill 2.5, clearance 3.4)
    until WP-std lands: one body each; the base's thinnest wall (measure.thickness, rays) is the 2 mm wall: the square
    corner posts leave 2 mm round each tapped hole and join the walls at 90 deg (no pocket); the lid prints outer face
    down (z 0 .. 2 + 4); every intent passes check.intent; the nested steps are saved only under box1_tmp_* names."""
    from cad_for_ai.core.result import Result
    from cad_for_ai.testing import approx, call, stub_op

    def spec(**p: Any) -> Result:
        kind = p.get("kind", "clearance")
        return Result(data={"tap_drill_mm": 2.5, "diameter_mm": 2.5 if kind == "tap" else 3.4})

    with stub_op("std.hole_spec", fn=spec):
        res = call("gen.enclosure", inner_mm=[50, 30, 20], feature="box1")
        asm = res.models["out"]
        base, lid = _mesh(asm.part_model("base")), _mesh(asm.part_model("lid"))
        assert base.bodies() == 1 and lid.bodies() == 1
        assert (lid.bbox()[0][2], lid.bbox()[1][2]) == (approx(0.0, abs=1e-9), approx(6.0, abs=1e-6))
        walls = call("measure.thickness", model=asm.part_model("base"), limit_mm=2.0)
        assert walls.data["min_mm"] == approx(2.0, abs=0.01)
        assert _intent_status(asm, "box") == {"box1_clearance": "pass", "box1_min_wall": "pass"}
    names = set(ws.names()) - {"box", "box1", "box1-base", "box1-lid"}
    assert names and all(n.startswith("box1_tmp_") for n in names)


def test_snap_and_slide_lids_fit(ws: Any) -> None:
    """Snap lid: outer 54 x 34 x 24, the lid's beads sit in the base's grooves without touching (assembly
    interference 0); slide lid: outer 54 x 34 x (20 + 2.5 x 2 + 0.2) = 25.2 and the lid plate keeps 0.2 mm from the
    grooves all round. Every intent of both passes check.intent: the clearance, and the walls (snap: 2 - 0.5 behind
    the bead grooves, whose tops lie a full wall under the rim; slide: 1 mm behind and over the lid's grooves, the
    door end left square), each less 0.025."""
    from cad_for_ai.testing import approx, call

    snap = call("gen.enclosure", inner_mm=[50, 30, 20], lid="snap")
    assert snap.data["outer_mm"] == [54.0, 34.0, 24.0]
    base, lid = _closed(snap.models["out"])
    assert (base.manifold ^ lid.manifold).volume() == approx(0.0, abs=1e-6)
    assert set(_intent_status(snap.models["out"], "snapbox").values()) == {"pass"}
    slide = call("gen.enclosure", inner_mm=[50, 30, 20], lid="slide")
    assert slide.data["outer_mm"] == [54.0, 34.0, approx(25.2)]
    base, lid = _closed(slide.models["out"])
    assert base.manifold.min_gap(lid.manifold, 1.0) == approx(0.2, abs=1e-3)
    assert set(_intent_status(slide.models["out"], "slidebox").values()) == {"pass"}


@pytest.mark.parametrize(
    ("op", "options", "roles"),
    [
        (
            "gen.bracket",
            {
                "kind": "L",
                "leg_a_mm": 8,
                "leg_b_mm": 10,
                "thickness_mm": 0.5,
                "width_mm": 6,
                "fillet_mm": 0.2,
                "holes": None,
            },
            ["out"],
        ),
        ("gen.bracket", {"kind": "T", "leg_a_mm": 80, "leg_b_mm": 15, "holes": "M2", "fillet_mm": 0.5}, ["out"]),
        ("gen.bracket", {"kind": "corner", "holes": "M4", "fillet_mm": 2}, ["out"]),
        ("gen.enclosure", {"inner_mm": [30, 30, 2], "corner_r_mm": 0, "lid": "screw"}, ["base", "lid"]),
        ("gen.enclosure", {"inner_mm": [20, 20, 12], "wall_mm": 1.3, "corner_r_mm": 1, "lid": "snap"}, ["base", "lid"]),
        (
            "gen.enclosure",
            {"inner_mm": [36, 19, 10], "wall_mm": 1.6, "corner_r_mm": 1, "lid": "slide"},
            ["base", "lid"],
        ),
    ],
)
def test_generated_parts_reopen_at_designed_size(ws, op, options, roles):
    from cad_for_ai import call
    from cad_for_ai.core.execute import in_process

    with in_process():
        generated = call(op, workspace=ws.root, **options)
        assert generated.ok, generated.error
        data = generated.unwrap().data
        total = 0.0
        for role in roles:
            ref = generated.models[role]
            original = call("measure.summary", model=ref, workspace=ws.root).unwrap().data
            volume = original["volume_mm3"]
            total += volume
            if op == "gen.enclosure":
                assert volume == pytest.approx(data[role + "_volume_mm3"], rel=1e-8)
            for ext in ("step", "stl", "3mf"):
                name = role + "." + ext
                call("io.write", model=ref, path=name, sidecar=False, workspace=ws.root).unwrap()
                loaded = call("io.read", path=name, units="mm", save_as="round_" + role + ext, workspace=ws.root)
                assert loaded.ok, loaded.error
                measured = call("measure.summary", model=loaded.models["out"], workspace=ws.root).unwrap().data
                assert measured["volume_mm3"] == pytest.approx(volume, rel=1e-7 if ext == "step" else 0.001)
                assert measured["size_mm"] == pytest.approx(original["size_mm"], abs=0.01)
                assert measured["bodies"] == 1 and measured["watertight"]
        assert total == pytest.approx(data["volume_mm3"], rel=1e-7)
        if op == "gen.enclosure":
            result = call("asm.interference", asm=generated.models["out"], workspace=ws.root).unwrap()
            assert result.data["max_overlap_mm3"] == pytest.approx(0, abs=1e-6)
            if options["lid"] == "screw":
                assert data["tap_depth_mm"] == 1
            else:
                assert data["lid_engagement_mm"] > 0
        else:
            locations = data["hole_locations"]["rows"]
            assert len(locations) == data["holes"]
            assert (data["hole_d_mm"] is not None) == bool(locations)
            assert all(ref in generated.model().names.names() for ref, _ in locations)


@pytest.mark.parametrize(("fastener", "diameter", "height"), [("M3", 2.5, 2.0), ("M10", 8.5, 8.0)])
def test_tap_tips_leave_the_full_floor_thickness(fastener, diameter, height):
    from build123d import Face

    from cad_for_ai.testing import call

    result = call("gen.enclosure", inner_mm=[60, 60, height], fastener=fastener, corner_r_mm=1)
    base = result.models["base"]
    points = [
        Face(f).bounding_box().min.Z for i, f in enumerate(base.faces()) if ".tip[" in (base.face_props(i).name or "")
    ]
    assert len(points) == 4
    expected = height + 2 - result.data["tap_depth_mm"] - (diameter / 2) / math.tan(math.radians(59))
    assert points == pytest.approx([expected] * 4, abs=1e-6)
    assert min(points) >= 2 - 1e-6

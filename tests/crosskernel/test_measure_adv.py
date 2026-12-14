"""Cross-kernel agreement of the advanced measurements: a B-rep and its
tessellation (kernel.convert.to_mesh at 0.01 mm / 2 deg, labels = face names) agree within the tessellation bound:
the chord tolerance for lengths, chord x perimeter for projected areas, chord x wetted area for volumes; face
types and counts are the same."""

from __future__ import annotations

import math

import pytest

import cad_for_ai
from cad_for_ai.ops.measure import capacity as _capacity  # noqa: F401 - registers the ops used below
from cad_for_ai.ops.measure import clearance as _clearance  # noqa: F401
from cad_for_ai.ops.measure import curvature as _curvature  # noqa: F401
from cad_for_ai.ops.measure import draft as _draft  # noqa: F401
from cad_for_ai.ops.measure import features as _features  # noqa: F401
from cad_for_ai.ops.measure import silhouette as _silhouette  # noqa: F401
from cad_for_ai.ops.measure import symmetry as _symmetry  # noqa: F401
from cad_for_ai.ops.measure import thickness as _thickness  # noqa: F401
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

CHORD = 0.01


def _pair(name: str, brep: object | None = None, **params: object) -> tuple[str, str]:
    """Save a B-rep (a fixture by default) and its tessellation; return their names."""
    from cad_for_ai.kernel.convert import to_mesh
    from cad_for_ai.kernel.fixtures import get_fixture

    model = brep if brep is not None else get_fixture(name, kernel="brep", **params)[0]
    cad_for_ai.save(model, f"{name}_b")
    cad_for_ai.save(to_mesh(model, tol_mm=CHORD, angle_deg=2.0), f"{name}_m")  # type: ignore[arg-type]
    return f"{name}_b", f"{name}_m"


def test_thickness_tube() -> None:
    """Tube 20/16: the ray minimum on the B-rep (samples on the exact faces) and on its tessellation agree within
    twice the chord tolerance (both lie within one chord of 2)."""
    b, m = _pair("tube")
    tb = call("measure.thickness", model=b, samples=1500).data["min_mm"]
    tm = call("measure.thickness", model=m, samples=1500).data["min_mm"]
    assert tb == approx(tm, abs=2 * CHORD) and tm == approx(2.0, abs=CHORD)


def test_curvature_and_draft() -> None:
    """The sphere's curvature (1/10) from BRepLProp and from the sphere fit of its tessellation agree within the
    fit's rel 1e-6 plus the chord's relative bound chord / r; the cone's draft (half angle atan(10/20) = 26.565 deg)
    agrees within the mesh band (abs_deg 0.5)."""
    b, m = _pair("sphere")
    kb = call("measure.curvature", target=b).data["k1_per_mm"]
    km = call("measure.curvature", target=m).data["k1_per_mm"]
    assert kb == approx(0.1, rel=1e-6) and km == approx(kb, rel=CHORD / 10 + 1e-6)
    cb, cm = _pair("cone")
    db = call("measure.draft", model=cb).data["faces"]["rows"]
    dm = call("measure.draft", model=cm).data["faces"]["rows"]
    side_b = next(r for r in db if -89 < r[1] < 89)
    side_m = next(r for r in dm if -89 < r[1] < 89)
    assert side_b[1] == approx(math.degrees(math.atan(10 / 20)), abs=1e-6)
    assert side_m[1] == approx(side_b[1], abs=0.5)


def test_features_plate_and_bracket() -> None:
    """The plate with four d5 holes and the bracket (d10 hole, four r2 fillets): the same features on both kernels,
    sizes within the chord tolerance."""
    for name in ("plate_holes", "bracket"):
        b, m = _pair(name)
        fb = call("measure.features", model=b).data
        fm = call("measure.features", model=m).data
        assert fb["counts"] == fm["counts"]
        for kind in ("holes", "fillets"):
            for rb, rm in zip(fb[kind]["rows"], fm[kind]["rows"]):
                assert rb[0] == rm[0] and rb[1] == approx(rm[1], abs=CHORD)
    assert fb["counts"]["fillets"] == 4 and fb["counts"]["holes"] == 1


def test_clearance_symmetry_silhouette() -> None:
    """two_boxes: the exact B-rep gap 0.500 and the tessellation's agree (planar faces: exact on both); the box's
    three mirror planes on both; the sphere's top silhouette pi r^2 on the B-rep path and on the tessellation within
    chord x perimeter."""
    b, m = _pair("two_boxes")
    gb = call("measure.clearance", a=f"{b}::bodies(nth=0)", b=f"{b}::bodies(nth=1)").data["min_gap_mm"]
    gm = call("measure.clearance", a=f"{m}::bodies(nth=0)", b=f"{m}::bodies(nth=1)").data["min_gap_mm"]
    assert gb == approx(0.5, abs=1e-9) and gm == approx(gb, abs=1e-9)
    xb, xm = _pair("box")
    assert len(call("measure.symmetry", model=xb).data["planes"]["rows"]) == 3
    assert len(call("measure.symmetry", model=xm).data["planes"]["rows"]) == 3
    sb, sm = _pair("sphere")
    ab = call("measure.silhouette", model=sb).data["area_mm2"]
    am = call("measure.silhouette", model=sm).data["area_mm2"]
    assert am == approx(ab, abs=CHORD * 2 * math.pi * 10) and ab == approx(math.pi * 100, abs=CHORD * 2 * math.pi * 10)


def test_capacity_cup() -> None:
    """A cup (inner r 29.2, 50 deep): the B-rep path is exact, pi r^2 50; its tessellation holds less by at most
    chord x the wetted area (2 pi r 50 + pi r^2)."""
    from build123d import Align, Cylinder, Pos

    from cad_for_ai.kernel.brep import BrepModel

    al = (Align.CENTER, Align.CENTER, Align.MIN)
    shape = Cylinder(31.2, 52, align=al) - Pos(0, 0, 2) * Cylinder(29.2, 60, align=al)
    b, m = _pair("cup", BrepModel.from_shape(shape, feature="cup"))
    vb = call("measure.capacity", model=b).data["cavity_mm3"]
    vm = call("measure.capacity", model=m).data["cavity_mm3"]
    wetted = 2 * math.pi * 29.2 * 50 + math.pi * 29.2**2
    assert vb == approx(math.pi * 29.2**2 * 50, rel=1e-9)
    assert 0 <= vb - vm <= CHORD * wetted

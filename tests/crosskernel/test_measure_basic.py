"""Cross-kernel agreement of the measurement basics (ARCHITECTURE.md 2.5 rule 5, 8.9, 12.1): a B-rep and its
tessellation (kernel.convert.to_mesh at the default 0.01 mm / 2 deg) agree within the tessellation bound the mesh
results declare (method tess: rel 4 (1 - cos 2 deg), abs_mm = the chord tolerance) plus the B-rep's rel 1e-9, and
crosscheck=true raises no W_CROSSCHECK_MISMATCH. The torus is marked slow: kernel.convert.to_mesh meshes it twice
(about 260,000 triangles at 2 deg) and takes about a minute on a loaded machine."""

from __future__ import annotations

import pytest

from cad_for_ai.ops.measure import area as _area  # noqa: F401 - registers the ops used below
from cad_for_ai.ops.measure import bbox as _bbox  # noqa: F401
from cad_for_ai.ops.measure import distance as _distance  # noqa: F401
from cad_for_ai.ops.measure import mass as _mass  # noqa: F401
from cad_for_ai.ops.measure import point as _point  # noqa: F401
from cad_for_ai.ops.measure import section as _section  # noqa: F401
from cad_for_ai.ops.measure import stability as _stability  # noqa: F401
from cad_for_ai.ops.measure import summary as _summary  # noqa: F401
from cad_for_ai.ops.measure import topology as _topology  # noqa: F401
from cad_for_ai.ops.measure import volume as _volume  # noqa: F401

pytestmark = pytest.mark.brep

FIXTURES = [
    "cylinder",
    "sphere",
    "cone",
    "tube",
    pytest.param("torus", marks=pytest.mark.slow),
    "chamfer_block",
    "bracket",
    "hollow_sphere",
]


def _pair(name: str) -> tuple:
    """(B-rep fixture, its tessellation at 0.01 mm / 2 deg)."""
    from cad_for_ai.kernel.convert import to_mesh
    from cad_for_ai.kernel.fixtures import get_fixture

    brep, _ = get_fixture(name, kernel="brep")
    return brep, to_mesh(brep, tol_mm=0.01, angle_deg=2.0)


def _band(value: float, unit: str, accuracies: list[dict]) -> float:
    """The sum of the two runs' declared bands for a value in `unit` (abs_<unit>, else rel x |value|)."""
    total = 0.0
    for acc in accuracies:
        if f"abs_{unit}" in acc:
            total += float(acc[f"abs_{unit}"])
        else:
            total += float(acc.get("rel", 0.0)) * abs(value)
    return total


@pytest.mark.parametrize("name", FIXTURES)
def test_mass_volume_area_agree(name: str) -> None:
    """Volume, mass, centre of mass, principal moments and area of each B-rep and its tessellation agree within
    the declared bands; the tessellation is reported as method tess."""
    from cad_for_ai.testing import call

    brep, mesh = _pair(name)
    a = call("measure.mass", model=brep, density_g_cm3=1.0)
    b = call("measure.mass", model=mesh, density_g_cm3=1.0)
    assert b.method == "tess" and a.method == "exact_brep"
    accs = [a.accuracy, b.accuracy]
    for key, unit in (("volume_mm3", "mm3"), ("mass_g", "g")):
        assert abs(a.data[key] - b.data[key]) <= _band(a.data[key], unit, accs)
    for x, y in zip(a.data["principal_g_mm2"], b.data["principal_g_mm2"]):
        assert abs(x - y) <= _band(x, "g_mm2", accs)
    for x, y in zip(a.data["com_mm"], b.data["com_mm"]):
        assert abs(x - y) <= _band(x, "mm", accs)
    sa = call("measure.area", target=brep_ref(brep, "ca", name))
    sb = call("measure.area", target=brep_ref(mesh, "cb", name))
    assert abs(sa.data["area_mm2"] - sb.data["area_mm2"]) <= _band(
        sa.data["area_mm2"], "mm2", [sa.accuracy, sb.accuracy]
    )


def brep_ref(model: object, prefix: str, name: str) -> str:
    """Save a model under a unique name and return it (entity ops take refs)."""
    import cad_for_ai

    return cad_for_ai.save(model, f"{prefix}_{name}").split("@")[0]


@pytest.mark.parametrize("name", FIXTURES)
def test_boxes_sections_topology_agree(name: str) -> None:
    """Axis-aligned boxes agree within the chord tolerance (the tessellation's vertices lie on the surface); the
    section at mid height within the band of its area; genus and voids are the same."""
    from cad_for_ai.testing import call

    brep, mesh = _pair(name)
    ba, bb = call("measure.bbox", model=brep), call("measure.bbox", model=mesh)
    tol = bb.accuracy["abs_mm"]
    for x, y in zip(ba.data["size_mm"], bb.data["size_mm"]):
        assert abs(x - y) <= 2 * tol
    lo, hi = brep.bbox()
    z = 0.5 * (lo[2] + hi[2])
    sa = call("measure.section", model=brep, plane=f"plane:z={z}")
    sb = call("measure.section", model=mesh, plane=f"plane:z={z}")
    assert (
        abs(sa.data["area_mm2"] - sb.data["area_mm2"])
        <= _band(sa.data["area_mm2"], "mm2", [sa.accuracy, sb.accuracy]) + tol * sa.data["perimeter_mm"]
    )
    ta, tb = call("measure.topology", model=brep), call("measure.topology", model=mesh)
    assert (ta.data["genus"], ta.data["voids"], ta.data["bodies"]) == (tb.data["genus"], tb.data["voids"], 1)


@pytest.mark.parametrize("name", ["cylinder", "cone", "tube", "chamfer_block", "bracket"])
def test_obb_stability_distance_agree(name: str) -> None:
    """Oriented boxes (sorted sizes), the stand test on the flat foot and the distance from the point (30, 25, 20)
    of each B-rep and its tessellation agree within the two declared bands. Curved feet (sphere, torus) are left
    out on purpose: the B-rep's exact point or circle contact and the polyhedron's near-floor facets inside the
    0.01 mm band are different supports (see docs/design/impl_notes/fix-measure-a.md)."""
    from cad_for_ai.testing import call

    brep, mesh = _pair(name)
    oa, ob = call("measure.bbox", model=brep, oriented=True), call("measure.bbox", model=mesh, oriented=True)
    band = oa.accuracy["obb_size_mm"] + ob.accuracy["abs_mm"]
    for x, y in zip(sorted(oa.data["obb_size_mm"]), sorted(ob.data["obb_size_mm"])):
        assert abs(x - y) <= band
    sa, sb = call("measure.stability", model=brep), call("measure.stability", model=mesh)
    assert sa.data["stable"] == sb.data["stable"]
    assert abs(sa.data["tip_angle_deg"] - sb.data["tip_angle_deg"]) <= _band(
        sa.data["tip_angle_deg"], "deg", [sa.accuracy, sb.accuracy]
    )
    da = call("measure.distance", a="point(30,25,20)", b=brep_ref(brep, "da", name))
    db = call("measure.distance", a="point(30,25,20)", b=brep_ref(mesh, "db", name))
    assert db.method == "tess" and abs(da.data["distance_mm"] - db.data["distance_mm"]) <= (
        da.accuracy["abs_mm"] + db.accuracy["abs_mm"]
    )


@pytest.mark.parametrize(
    "op,params",
    [
        ("measure.mass", {"model": "fixture:bracket", "material": "material:al6061"}),
        ("measure.volume", {"model": "fixture:sphere:kernel=brep"}),
        ("measure.summary", {"model": "fixture:tube:kernel=brep"}),
        ("measure.section", {"model": "fixture:tube:kernel=brep", "plane": "plane:z=10"}),
        ("measure.point", {"model": "fixture:cone:kernel=brep", "at_mm": [0, 0, 30]}),
        ("measure.topology", {"model": "fixture:bracket"}),
        ("measure.stability", {"model": "fixture:cylinder:kernel=brep"}),
    ],
)
def test_crosscheck_has_no_mismatch(op: str, params: dict) -> None:
    """crosscheck=true reruns the op on the tessellation (section 4.4) and compares every number with the two
    declared bands: no W_CROSSCHECK_MISMATCH."""
    import cad_for_ai

    env = cad_for_ai.call(op, crosscheck=True, **params)
    assert env.ok, env.error
    codes = [w["code"] for w in env.warn]
    assert "W_CROSSCHECK_MISMATCH" not in codes, env.warn

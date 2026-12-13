"""Conversions and planar sections (ARCHITECTURE.md 2.4, 4.10.6 and 8.1 "Conversions"): the B-rep sphere r10 at
0.01 mm, faceted to_brep, tolerance scaling with model size and coarsening under max_tris, and the bracket section
at z = 4 (2400 - 25 pi - 4 (4 - pi) = 2318.027 mm2) with true arcs."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError


class FakeCtx:
    """Collects ctx.warn calls."""

    def __init__(self) -> None:
        self.warnings: list[tuple[str, str]] = []

    def warn(self, code: str, msg: str, **data: Any) -> None:
        self.warnings.append((code, msg))


@pytest.mark.brep
def test_sphere_r10_tessellates_within_tolerance() -> None:
    """Sphere r10 at tol 0.01 mm, 2 deg: |volume_delta_pct| <= 0.2 against BRepGProp, max_dev_mm <= 0.011 sampled on
    the exact surface, and the face name survives as the triangle label."""
    from cad_for_ai.kernel.convert import deviation_report, to_mesh
    from cad_for_ai.kernel.fixtures import get_fixture

    sphere, _exact = get_fixture("sphere", kernel="brep")
    mesh = to_mesh(sphere, tol_mm=0.01, angle_deg=2.0)
    report = deviation_report(sphere, mesh)
    assert report["chord_tol_mm"] == pytest.approx(0.01)
    assert abs(report["volume_delta_pct"]) <= 0.2
    assert 0.0 < report["max_dev_mm"] <= 0.011
    assert mesh.names.names() == ["sphere.surface"]
    assert mesh.provenance is not None and mesh.provenance.tess == {"tol_mm": 0.01, "angle_deg": 2.0}


@pytest.mark.brep
def test_tessellation_keeps_bracket_names_and_tags() -> None:
    """Every bracket face name labels its triangles; tags and intents travel with the converted model."""
    from cad_for_ai.kernel.convert import to_mesh
    from cad_for_ai.kernel.fixtures import get_fixture

    bracket, exact = get_fixture("bracket")
    tagged = bracket.evolve(tags={"mount": "hole.wall[0]"})
    mesh = to_mesh(tagged, tol_mm=0.01, angle_deg=2.0)
    assert sorted(mesh.names.names()) == sorted(bracket.names.names())
    assert dict(mesh.tags) == {"mount": "hole.wall[0]"}
    groups = mesh.label_groups()
    assert len(groups) == 11 and 0 not in groups
    # polygonal hole (inscribed): the mesh keeps slightly more material than the exact solid
    assert 0 < mesh.manifold.volume() - exact["volume_mm3"] < 0.2


def test_faceted_to_brep_of_a_cube_is_exact() -> None:
    """The mesh cube 10 becomes a B-rep of 6 planar faces (coplanar triangles unified per label) with V = 1000.000
    and the mesh labels as face names."""
    pytest.importorskip("OCP")
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    from cad_for_ai.kernel.convert import to_brep
    from cad_for_ai.kernel.fixtures import get_fixture

    cube, exact = get_fixture("cube")
    brep = to_brep(cube)
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(brep.shape, props)
    assert props.Mass() == pytest.approx(exact["volume_mm3"], rel=1e-12)
    assert len(brep.faces()) == 6
    assert sorted(brep.names.names()) == sorted(cube.names.names())
    assert brep.meta["faceted"] is True
    assert brep.check() == []


def test_faceted_to_brep_numbers_the_facets_of_one_label() -> None:
    """A 32-gon cylinder keeps 32 wall facets (not coplanar): cylinder.wall~1 .. ~32; the volume equals the polygon
    prism 16 r^2 sin(2 pi / 32) h."""
    pytest.importorskip("OCP")
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    from cad_for_ai.kernel.convert import to_brep
    from cad_for_ai.kernel.fixtures import get_fixture

    cyl, exact = get_fixture("cylinder", segments=32)
    brep = to_brep(cyl)
    names = brep.names.names()
    assert len([n for n in names if n.startswith("cylinder.wall~")]) == 32
    assert brep.names.ids("cylinder.wall") == sorted(brep.names.ids("cylinder.wall"))
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(brep.shape, props)
    assert props.Mass() == pytest.approx(16 * 25 * math.sin(2 * math.pi / 32) * 20, rel=1e-12)
    assert exact["volume_mm3"] == pytest.approx(props.Mass(), rel=1e-12)


def test_primitives_builds_planes_and_refuses_curved_regions_at_once() -> None:
    """method=primitives merges coplanar facets into exact planes: the mesh cube gives 6 planar faces, V 1000, and the
    regular 8-gon prism r 10, h 20 (planar sides) 8 + 2 planar faces with V = 4 r^2 sin(2 pi / 8) h = 2828.427;
    curved regions (the cylinder's wall, the cone's, the sphere) raise E_NOT_IMPLEMENTED with retry method=faceted
    before any B-rep is built."""
    pytest.importorskip("OCP")
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    from cad_for_ai.kernel.convert import to_brep
    from cad_for_ai.kernel.fixtures import get_fixture

    for name, params, faces, volume in (
        ("cube", {}, 6, 1000.0),
        ("prism", {"n": 8}, 10, 4 * 100 * math.sin(2 * math.pi / 8) * 20),
    ):
        mesh, _ = get_fixture(name, **params)
        brep = to_brep(mesh, method="primitives")
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(brep.shape, props)
        assert props.Mass() == pytest.approx(volume, rel=1e-12)
        assert len(brep.faces()) == faces
        assert {brep.face_props(i).type for i in range(faces)} == {"plane"}
        assert brep.meta["primitives"] is True and brep.check() == []
    for name in ("cylinder", "cone", "sphere"):
        mesh, _ = get_fixture(name)
        with pytest.raises(CadError) as err:
            to_brep(mesh, method="primitives")
        assert err.value.code == "E_NOT_IMPLEMENTED" and err.value.retry == {"method": "faceted"}


@pytest.mark.brep
def test_tessellating_an_open_face_is_a_clean_error() -> None:
    """A single face is no solid: its tessellation is an open sheet, which manifold3d 4.0 rejects by raising
    ManifoldError; the kernel reports E_GEOM_OP_FAILED saying to tessellate closed solids (never the raw exception).
    A triangle soup whose shared vertices differ by 1e-9 mm is welded by the retry on Mesh64.merge()."""
    import manifold3d as m3
    import numpy as np
    from build123d import Rectangle

    from cad_for_ai.kernel.brep import BrepModel, _manifold_from_arrays
    from cad_for_ai.kernel.convert import to_mesh

    sheet = BrepModel.from_shape(Rectangle(10, 10).face(), feature="sheet")
    for convert in (lambda: sheet.tessellate(0.01, 2.0), lambda: to_mesh(sheet, tol_mm=0.01, angle_deg=2.0)):
        with pytest.raises(CadError) as err:
            convert()
        assert err.value.code == "E_GEOM_OP_FAILED" and "closed solids" in (err.value.fix or "")
    cube = m3.Manifold.cube((10, 10, 10)).to_mesh64()
    corners = np.asarray(cube.vert_properties)[:, :3][np.asarray(cube.tri_verts, dtype=np.int64)].reshape(-1, 3)
    noisy = corners + np.random.default_rng(0).normal(scale=1e-9, size=corners.shape)
    soup = np.arange(len(corners)).reshape(-1, 3)
    assert _manifold_from_arrays(noisy, soup, np.ones(len(soup), dtype=np.uint32)).volume() == pytest.approx(1000.0)


@pytest.mark.brep
def test_large_model_tolerance_scales_and_coarsening_warns() -> None:
    """A cylinder r 5e4, h 1e5 (bbox 1e5 x 1e5 x 1e5, diagonal sqrt(3) 1e5 = 173205 mm) tessellates at
    max(0.01, 1e-5 x diagonal) = 1.73205 mm under max_tris; with max_tris 1000 the tolerance is doubled (and the angle once the count stops
    falling) until it fits, and W_LOW_RESOLUTION is reported."""
    from build123d import Cylinder

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.convert import chord_tolerance, to_mesh

    big = BrepModel.from_shape(Cylinder(5e4, 1e5), feature="big")
    diag = math.sqrt(3) * 1e5
    assert chord_tolerance(big, 0.01) == pytest.approx(1e-5 * diag, rel=1e-12)
    ctx = FakeCtx()
    mesh = to_mesh(big, tol_mm=0.01, angle_deg=2.0, ctx=ctx)  # type: ignore[arg-type]
    assert mesh.provenance.tess["tol_mm"] == pytest.approx(1e-5 * diag, rel=1e-12)  # type: ignore[union-attr,index]
    assert mesh.manifold.num_tri() <= 5_000_000
    assert ctx.warnings == []
    coarse = to_mesh(big, tol_mm=0.01, angle_deg=2.0, max_tris=1000, ctx=ctx)  # type: ignore[arg-type]
    tess = coarse.provenance.tess  # type: ignore[union-attr]
    assert coarse.manifold.num_tri() <= 1000
    assert tess["tol_mm"] > 1e-5 * diag  # type: ignore[index]
    assert tess["requested_tol_mm"] == pytest.approx(1e-5 * diag, rel=1e-12)  # type: ignore[index]
    ratio = tess["tol_mm"] / tess["requested_tol_mm"]  # type: ignore[index]
    assert ratio == pytest.approx(2 ** round(math.log2(ratio)), rel=1e-12)  # doubled, k times
    assert [c for c, _m in ctx.warnings] == ["W_LOW_RESOLUTION"]


def test_to_mesh_passes_meshes_through_and_rejects_2d() -> None:
    """mesh -> itself; a sketch has no mesh conversion (E_KERNEL_MISMATCH)."""
    from cad_for_ai.kernel.convert import to_mesh
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.sketch import SketchModel

    cube, _ = get_fixture("cube")
    assert to_mesh(cube, tol_mm=0.01, angle_deg=2.0) is cube
    sk = SketchModel(entities=[{"id": "e0", "type": "circle", "c": [0, 0], "r": 5}])
    with pytest.raises(CadError) as err:
        to_mesh(sk, tol_mm=0.01, angle_deg=2.0)
    assert err.value.code == "E_KERNEL_MISMATCH"


@pytest.mark.brep
def test_bracket_section_at_z4_is_exact_with_true_arcs() -> None:
    """Area 2400 - 25 pi - 4 (4 - pi) = 2318.027 mm2; one outer loop (CCW) with four r2 corner arcs and one hole
    loop (CW) that is the full r5 circle at (15, 0)."""
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.sections import planar_section

    bracket, _ = get_fixture("bracket")
    sec = planar_section(bracket, "plane:z=4")
    assert sec.area_mm2 == pytest.approx(2400 - 25 * math.pi - 4 * (4 - math.pi), rel=1e-12)
    assert round(sec.area_mm2, 3) == 2318.027
    assert sec.plane == ((0.0, 0.0, 4.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    assert len(sec.loops) == 2
    areas = [
        0.5 * float(np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(np.roll(p[:, 0], -1), p[:, 1])) for p in sec.loops
    ]
    assert areas[0] > 0 > areas[1]
    corners = [a for a in sec.arcs if a["r"] == pytest.approx(2.0)]
    holes = [a for a in sec.arcs if a["r"] == pytest.approx(5.0)]
    assert len(corners) == 4 and len(holes) == 1
    assert sorted((round(a["c"][0], 9), round(a["c"][1], 9)) for a in corners) == [
        (-28.0, -18.0),
        (-28.0, 18.0),
        (28.0, -18.0),
        (28.0, 18.0),
    ]
    assert all(abs(a["a1_deg"] - a["a0_deg"]) == pytest.approx(90.0) for a in corners)
    hole = holes[0]
    assert hole["c"] == pytest.approx([15.0, 0.0], abs=1e-12)
    assert hole["a1_deg"] - hole["a0_deg"] == pytest.approx(-360.0)  # clockwise: a hole
    assert hole["loop"] == 1


@pytest.mark.brep
def test_section_planes_and_frames() -> None:
    """The xz plane (normal -y, the front view) through the bracket cuts the hole: 60 x 8 - 10 x 8 = 400; the yz
    plane at x = 15: 40 x 8 - 10 x 8 = 240; plane(plate.end) is the top face itself (a section of the solid's
    closure): 2400 - 25 pi - 4 (4 - pi) = 2318.027, in the face's frame at z = 8."""
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.sections import planar_section

    bracket, _ = get_fixture("bracket")
    xz = planar_section(bracket, "xz")
    assert xz.plane[2] == (0.0, -1.0, 0.0)
    assert xz.area_mm2 == pytest.approx(400.0, rel=1e-12)
    assert planar_section(bracket, "plane:x=15").area_mm2 == pytest.approx(240.0, rel=1e-12)
    mid = planar_section(bracket, "plane:y=0")
    assert mid.area_mm2 == pytest.approx(400.0, rel=1e-12)
    top = planar_section(bracket, "plane(plate.end)")
    assert top.area_mm2 == pytest.approx(2400 - 25 * math.pi - 4 * (4 - math.pi), rel=1e-12)
    assert top.plane[0][2] == pytest.approx(8.0) and top.plane[2] == (0.0, 0.0, 1.0)


@pytest.mark.brep
def test_sections_at_face_planes_agree_on_both_kernels() -> None:
    """One boundary rule on both kernels: the section of the solid's closure, so a face lying in the plane is part
    of it. The cube 10 (z 0..10, x and y -5..5) has 10 x 10 = 100 at its bottom (z = 0), top (z = 10), both x sides
    (x = 5 and x = -5) and plane(cube.top); Manifold.slice alone gives 0 at the top and +x faces. A 4 x 4 x 2 boss on
    the cube's top: the closure at z = 10 is the 100 face (the step), 16 at z = 11."""
    from build123d import Box, Pos

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.sections import planar_section

    for kernel in ("mesh", "brep"):
        cube, _ = get_fixture("cube", kernel=kernel)
        for plane in ("plane:z=0", "plane:z=10", "plane:x=5", "plane:x=-5", "plane(cube.top)", "plane(cube.side[+x])"):
            assert planar_section(cube, plane).area_mm2 == pytest.approx(100.0, rel=1e-9), (kernel, plane)
    stepped_brep = BrepModel.from_shape(Pos(0, 0, 5) * Box(10, 10, 10) + Pos(0, 0, 11) * Box(4, 4, 2), feature="s")
    stepped_mesh = stepped_brep.tessellate(0.01, 2.0)
    for model in (stepped_brep, stepped_mesh):
        assert planar_section(model, "plane:z=10").area_mm2 == pytest.approx(100.0, rel=1e-9)
        assert planar_section(model, "plane:z=11").area_mm2 == pytest.approx(16.0, rel=1e-9)
        assert planar_section(model, "plane:z=12").area_mm2 == pytest.approx(16.0, rel=1e-9)


def test_mesh_section_moves_the_plane_to_z() -> None:
    """Manifold.slice of the mesh cube at z = 5 is the 10 x 10 square; a section along yz through x = 2 is 10 x 10;
    the 64-gon prism at z = 10 is the polygon 32 r^2 sin(2 pi / 64)."""
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.sections import planar_section

    cube, _ = get_fixture("cube")
    assert planar_section(cube, "plane:z=5").area_mm2 == pytest.approx(100.0, rel=1e-12)
    assert planar_section(cube, "plane:x=2").area_mm2 == pytest.approx(100.0, rel=1e-12)
    prism, _ = get_fixture("prism")
    sec = planar_section(prism, "xy" if False else "plane:z=10")
    assert sec.area_mm2 == pytest.approx(32 * 100 * math.sin(2 * math.pi / 64), rel=1e-12)
    assert sec.arcs == []
    with pytest.raises(CadError):
        planar_section(cube, "plane(nothing.here)")


@pytest.mark.brep
def test_both_kernels_report_faces_and_edges_alike() -> None:
    """Code handling either kernel reads one shape: a sphere's axis_point_mm is its centre (0, 0, 10) on both
    (fixture sphere r 10 resting on z = 0), and edge_names() maps names to polylines on both (the bracket's hole
    rim is a closed circle r 5 around (15, 0, 8); edge_name_list() gives the B-rep names by edge id)."""
    import numpy as np

    from cad_for_ai.kernel.fixtures import get_fixture

    for kernel in ("brep", "mesh"):
        sphere, _ = get_fixture("sphere", kernel=kernel)
        label = sphere.names.ids("sphere.surface")[0]
        assert sphere.face_props(label).axis_point_mm == pytest.approx((0.0, 0.0, 10.0), abs=1e-9)
    bracket, _ = get_fixture("bracket")
    mesh = bracket.tessellate(0.01, 2.0)
    for model in (bracket, mesh):
        rims = model.edge_names()
        assert set(rims) == {n for n in bracket.edge_name_list() if n != "hole.wall[0]^hole.wall[0]"} | (
            {"hole.wall[0]^hole.wall[0]"} if model is bracket else set()
        )
        rim = np.asarray(rims["hole.wall[0]^plate.end"])
        assert np.allclose(rim[0], rim[-1])
        assert np.allclose(np.hypot(rim[:, 0] - 15.0, rim[:, 1]), 5.0, atol=1e-9) and np.allclose(rim[:, 2], 8.0)

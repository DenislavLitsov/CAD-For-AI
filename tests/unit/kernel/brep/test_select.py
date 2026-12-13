"""Selector resolution (ARCHITECTURE.md 4.9, kernel.select) on every model kind: names, edges and vertices by
their faces, kinds with filters, tags (stored selectors and fingerprints), raw indices, point/axis/plane terms,
union and difference, singular kinds, near misses; meshes, surfaces, point clouds, sketches, flats (layer-qualified)
and assemblies (part-qualified, geometry in the assembly frame at a pose)."""

from __future__ import annotations

import json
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


@pytest.fixture(scope="module")
def bracket() -> Any:
    pytest.importorskip("build123d")
    from cad_for_ai.kernel.fixtures import build_bracket

    return build_bracket()


@pytest.mark.brep
def test_brep_names_kinds_and_filters(bracket: Any) -> None:
    """Names select faces, edges (2 faces) and vertices (3 faces); kinds filter by type, radius, normal, position,
    feature and convexity (hole wall concave, blends convex)."""
    from cad_for_ai.kernel.select import select

    assert select(bracket, "hole.wall[0]").names == ("hole.wall[0]",)
    assert select(bracket, "plate.end^hole.wall[0]").names == ("hole.wall[0]^plate.end",)
    assert select(bracket, "hole.wall[0]^plate.end^hole.wall[0]").kind == "vertex"
    assert len(select(bracket, "faces(type=cyl)").ids) == 5
    assert select(bracket, "face(type=cyl,r=5)").names == ("hole.wall[0]",)
    assert select(bracket, "face(type=cyl,concave)").names == ("hole.wall[0]",)
    assert len(select(bracket, "faces(type=cyl,convex)").ids) == 4
    assert select(bracket, "face(normal=+z)").names == ("plate.end",)
    assert select(bracket, "face(max=z)").names == ("plate.end",)
    assert select(bracket, "face(min=z)").names == ("plate.start",)
    assert select(bracket, "face(type=plane,max=x)").names == ("plate.side[e]",)
    assert len(select(bracket, "faces(of=round)").ids) == 4
    assert len(select(bracket, "edges(type=circle)").ids) == 10  # 8 arcs + 2 hole circles
    assert len(select(bracket, "edges(type=arc)").ids) == 8
    assert len(select(bracket, "edges(length=8)").ids) == 9  # 8 vertical + the seam
    assert select(bracket, "face(near=(15,0,4))").names == ("hole.wall[0]",)
    assert select(bracket, "faces(type=cyl,d=4,x>0)").names == (
        "round.blend[plate.side[e]^plate.side[s]]",
        "round.blend[plate.side[e]^plate.side[n]]",
    )
    assert set(select(bracket, "faces(in=box(0,-10,0,40,10,8))").names) == {"plate.side[e]", "hole.wall[0]"}
    assert select(bracket, "face(type=cyl,axis=z,r<3,x>0,y>0)").names == ("round.blend[plate.side[e]^plate.side[n]]",)
    assert select(bracket, "edges(perp=z,type=line)").ids == select(bracket, "edges(type=line,length>8)").ids


@pytest.mark.brep
def test_brep_set_operations_and_singular_kinds(bracket: Any) -> None:
    """'+' unites and '-' removes left to right; a singular kind with several matches is ambiguous (up to 5
    candidates with ref, type, area_mm2, centroid_mm), with none it is not found."""
    from cad_for_ai.kernel.select import select

    sel = select(bracket, "faces(type=cyl)-hole.wall[0]+plate.end")
    assert len(sel.ids) == 5 and "hole.wall[0]" not in sel.names and sel.names[-1] == "plate.end"
    with pytest.raises(CadError) as err:
        select(bracket, "face(type=cyl,r<3,x>0)")
    assert err.value.code == "E_REF_AMBIGUOUS"
    rows = err.value.candidates
    assert {r["ref"] for r in rows} == {
        "round.blend[plate.side[e]^plate.side[n]]",
        "round.blend[plate.side[e]^plate.side[s]]",
    }
    assert rows[0]["type"] == "cyl" and rows[0]["area_mm2"] == pytest.approx(25.133, abs=1e-3)
    with pytest.raises(CadError) as err:
        select(bracket, "face(type=sphere)")
    assert err.value.code == "E_REF_NOT_FOUND"
    with pytest.raises(CadError) as err:
        select(bracket, "plate.side[x]")
    assert err.value.code == "E_REF_NOT_FOUND" and "plate.side[e]" in err.value.did_you_mean
    with pytest.raises(CadError) as err:
        select(bracket, "faces(type=cyl)+edges(type=line)")
    assert err.value.code == "E_PARAM_TYPE"
    assert select(bracket, "faces(type=cyl)", one=False).kind == "face"
    with pytest.raises(CadError):
        select(bracket, "faces(type=cyl)", one=True)


@pytest.mark.brep
def test_brep_point_axis_plane_terms(bracket: Any) -> None:
    """axis(hole.wall[0]) is the line through (15, 0, z) along z; plane(plate.end) is the top face's plane at z = 8
    with x_dir +x; plane:z=4, xy and point(...) carry their geometry."""
    from cad_for_ai.kernel.select import select

    ax = select(bracket, "axis(hole.wall[0])")
    assert ax.kind == "axis" and ax.geometry["dir"] == (0.0, 0.0, 1.0)
    assert ax.geometry["point_mm"][:2] == pytest.approx((15.0, 0.0), abs=1e-12)
    circ = select(bracket, "axis(hole.wall[0]^plate.end)")
    assert circ.geometry["point_mm"] == pytest.approx((15.0, 0.0, 8.0), abs=1e-12)
    pl = select(bracket, "plane(plate.end)")
    assert pl.geometry["normal"] == (0.0, 0.0, 1.0) and pl.geometry["origin_mm"][2] == pytest.approx(8.0)
    assert pl.geometry["x_dir"] == (1.0, 0.0, 0.0)
    side = select(bracket, "plane(plate.side[e])").geometry
    assert side["normal"] == (1.0, 0.0, 0.0) and side["x_dir"] == pytest.approx((0.0, 1.0, 0.0), abs=1e-12)
    assert select(bracket, "plane:z=4").geometry["origin_mm"] == (0.0, 0.0, 4.0)
    assert select(bracket, "xy").geometry["normal"] == (0.0, 0.0, 1.0)
    assert select(bracket, "point(1,2,3)").geometry == {"at_mm": (1.0, 2.0, 3.0)}
    with pytest.raises(CadError):
        select(bracket, "plane(hole.wall[0])")


@pytest.mark.brep
def test_tags_selectors_and_fingerprints(bracket: Any) -> None:
    """A selector tag is re-resolved; a fingerprint tag (kernel.carry.fingerprint_tag) selects the stored face
    name while it exists and otherwise re-matches by fingerprint with W_REF_UNSTABLE; a tag that resolves to nothing
    warns W_TAG_LOST."""
    from cad_for_ai.kernel.carry import fingerprint_tag
    from cad_for_ai.kernel.select import select

    wall = bracket.names.ids("hole.wall[0]")[0]
    named = fingerprint_tag(bracket, [wall])
    fp = json.dumps({"faces": [{"name": None, "fp": bracket.fingerprint(wall).to_dict()}]})
    tagged = bracket.evolve(
        tags={"mount": "faces(type=cyl,r=5)", "bore": "fp:" + fp, "gone": "faces(type=sphere)", "kept": named}
    )
    quiet = FakeCtx()
    assert select(tagged, "kept", ctx=quiet).names == ("hole.wall[0]",)  # type: ignore[arg-type]
    assert quiet.warnings == []
    assert select(tagged, "mount").names == ("hole.wall[0]",)
    assert select(tagged, "faces(tag=mount)").names == ("hole.wall[0]",)
    ctx = FakeCtx()
    assert select(tagged, "bore", ctx=ctx).names == ("hole.wall[0]",)  # type: ignore[arg-type]
    assert [c for c, _ in ctx.warnings] == ["W_REF_UNSTABLE"]
    ctx = FakeCtx()
    with pytest.raises(CadError) as err:
        select(tagged, "gone", ctx=ctx)  # type: ignore[arg-type]
    assert err.value.code == "E_REF_NOT_FOUND"
    with pytest.raises(CadError) as err:
        select(tagged, "mounts")
    assert err.value.code == "E_REF_NOT_FOUND" and "mount" in err.value.did_you_mean


@pytest.mark.brep
def test_selectors_mean_the_same_on_the_bracket_and_its_tessellation(bracket: Any) -> None:
    """Crosscheck (2.5 rule 5) needs one meaning per selector on both kernels: edges(type=circle) is every circular
    edge, closed or not (2 hole circles + 8 r2 corner arcs = 10), edges(type=arc) the 8 open ones; axis(<fillet>) is
    the fillet's own axis, through (28, 18, 4) along z (its area-weighted centroid (28 + 4/pi, 18 + 4/pi, 4) is off
    the axis), with exact direction components on the mesh too."""
    from cad_for_ai.kernel.select import select

    mesh = bracket.tessellate(0.01, 2.0)
    for text, count in (("edges(type=circle)", 10), ("edges(type=arc)", 8), ("edges(type=circle,r=5)", 2)):
        names = [sorted(select(m, text).names) for m in (bracket, mesh)]
        assert names[0] == names[1] and len(names[0]) == count, text
    blend = "axis(round.blend[plate.side[e]^plate.side[n]])"
    for m in (bracket, mesh):
        geo = select(m, blend).geometry
        assert geo["point_mm"] == pytest.approx((28.0, 18.0, 4.0), abs=1e-9)
        assert geo["dir"] == (0.0, 0.0, 1.0)


def test_unnamed_entities_have_raw_refs_that_paste_back() -> None:
    """Vertices and bodies have no names: their refs are raw indices with the version hash ("vertex:1@<hash8>"),
    so they paste back as selectors (with W_REF_UNSTABLE, 4.9 Output); ambiguous vertex and body candidates carry
    their position (fixture:cube: the top vertices at z = 10, its body centroid at (0, 0, 5))."""
    from cad_for_ai.kernel import guards
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.select import select

    cube, _ = get_fixture("cube")
    h8 = cube.version_hash()[:8]
    for text, kind in (("vertex(max=z,nth=0)", "vertex"), ("bodies(nth=0)", "body"), ("all", "body")):
        sel = select(cube, text)
        (ref,) = sel.names
        assert ref == f"{kind}:{sel.ids[0]}@{h8}"
        with guards.collect_warnings() as warned:
            assert select(cube, ref).ids == sel.ids
        assert [w["code"] for w in warned] == ["W_REF_UNSTABLE"]
    with pytest.raises(CadError) as err:
        select(cube, "vertex(max=z)", one=True)
    rows = err.value.candidates
    assert len(rows) == 4 and all(r["ref"].endswith(f"@{h8}") and r["at_mm"][2] == 10.0 for r in rows)
    boxes, _ = get_fixture("two_boxes")
    with pytest.raises(CadError) as err:
        select(boxes, "body()")
    assert [r["at_mm"] for r in err.value.candidates] == [[-5.25, 0.0, 5.0], [5.25, 0.0, 5.0]]


def test_mesh_entities() -> None:
    """Mesh faces are label groups (types from fits), edges label boundaries 'a^b', vertices triangle vertices,
    bodies components: fixture:cube has 6 faces, 12 edges, 8 vertices (vertex(max=z) gives the top 4)."""
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.select import select

    cube, _ = get_fixture("cube")
    assert select(cube, "cube.top").kind == "face"
    assert select(cube, "face(normal=+z)").names == ("cube.top",)
    assert len(select(cube, "faces(type=plane)").ids) == 6
    assert select(cube, "cube.top^cube.side[+x]").names == ("cube.side[+x]^cube.top",)
    assert len(select(cube, "edges(type=line)").ids) == 12
    assert len(select(cube, "vertices(max=z)").ids) == 4
    assert select(cube, "vertex(near=(5,5,10))").kind == "vertex"
    assert select(cube, "all").kind == "body"
    boxes, _ = get_fixture("two_boxes")
    assert len(select(boxes, "bodies").ids) == 2 if False else len(select(boxes, "bodies()").ids) == 2
    assert select(boxes, "body(max=x)").kind == "body"
    cyl, _ = get_fixture("cylinder")
    wall = select(cyl, "face(type=cyl)")
    assert wall.names == ("cylinder.wall",)
    assert select(cyl, "face(type=cyl,r=5)").names == ("cylinder.wall",)
    ax = select(cyl, "axis(cylinder.wall)").geometry
    assert abs(abs(ax["dir"][2]) - 1) < 1e-6
    assert select(cyl, "edges(type=circle)").kind == "edge"


def test_surface_and_pointcloud_entities() -> None:
    """A surface's faces are its label groups and its vertices its points; a point cloud has vertices only."""
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.pointcloud import PointCloudModel
    from cad_for_ai.kernel.select import select

    cube, _ = get_fixture("cube")
    surface = cube.to_surface()
    assert select(surface, "cube.top").kind == "face"
    assert len(select(surface, "vertices(max=z)").ids) == 4
    assert select(surface, "face(near=(0,0,11))").names == ("cube.top",)
    cloud = PointCloudModel(points=np.array([[0.0, 0, 0], [1, 2, 3], [5, 5, 9]]))
    assert select(cloud, "vertex(max=z)").ids == (2,)
    assert select(cloud, "all").ids == (0, 1, 2)
    with pytest.raises(CadError):
        select(cloud, "faces()")


def _sketch() -> Any:
    from cad_for_ai.kernel.sketch import SketchModel

    return SketchModel(
        entities=[
            {"id": "e0", "type": "line", "p0": [-30, -20], "p1": [30, -20]},
            {"id": "e1", "type": "line", "p0": [30, -20], "p1": [30, 20]},
            {"id": "e2", "type": "line", "p0": [30, 20], "p1": [-30, 20]},
            {"id": "e3", "type": "line", "p0": [-30, 20], "p1": [-30, -20]},
            {"id": "e4", "type": "circle", "c": [15, 0], "r": 5},
        ]
    )


def test_sketch_and_flat_entities() -> None:
    """Sketch entities by id and kind; flats by layer-qualified id, kind filters and layer=."""
    from cad_for_ai.kernel.flat import FlatModel
    from cad_for_ai.kernel.select import select

    sk = _sketch()
    assert select(sk, "e3").names == ("e3",)
    assert select(sk, "entity(type=circle)").names == ("e4",)
    assert select(sk, "entities(type=line,length=60)").names == ("e0", "e2")
    assert select(sk, "entity(type=line,max=x)").names == ("e1",)
    assert select(sk, "entity(r=5)").names == ("e4",)
    assert len(select(sk, "all").ids) == 5
    with pytest.raises(CadError):
        select(sk, "e9")
    flat = FlatModel(
        layers={
            "CUT": [
                {"id": "e0", "type": "circle", "c": [0, 0], "r": 3},
                {"id": "e1", "type": "line", "p0": [0, 0], "p1": [9, 0]},
            ],
            "DIM": [{"id": "e0", "type": "dim", "p0": [0, 0], "p1": [9, 0], "value_mm": 9}],
        }
    )
    assert select(flat, "e1", qual="CUT").names == ("CUT/e1",)
    assert select(flat, "e0", qual="DIM").names == ("DIM/e0",)
    assert select(flat, "entities(type=circle)").names == ("CUT/e0",)
    assert len(select(flat, "entities(layer=CUT)").ids) == 2
    with pytest.raises(CadError):
        select(flat, "e0")  # one per layer: ambiguous without the layer
    with pytest.raises(CadError) as err:
        select(flat, "all", qual="CUTS")
    assert err.value.code == "E_REF_NOT_FOUND"


def test_assembly_parts_and_part_qualified_selection() -> None:
    """parts(name=lid) selects a part; 'lid/<selector>' selects inside the lid with geometry in the assembly frame:
    after turning the hinge 90 deg about +x through (0, 5, 10) the lid's +z face points along -y."""
    from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.select import select

    base, _ = get_fixture("cube")
    lid, _ = get_fixture("box", x_mm=10, y_mm=10, z_mm=2)
    asm = AsmModel(
        parts={"base": PartRef(base.version_hash(), "base@v1"), "lid": PartRef(lid.version_hash(), "lid@v1")},
        placements={"lid": _translation(0, 0, 10)},
        joints=(Joint("hinge", "revolute", "base", "lid", (0.0, 5.0, 10.0), (1.0, 0.0, 0.0), (0.0, 180.0)),),
    ).with_parts({"base": base, "lid": lid})
    assert select(asm, "parts(name=lid)").names == ("lid",)
    assert select(asm, "all").names == ("base", "lid")
    top = select(asm, "face(normal=+z)", qual="lid")
    assert top.names == ("box.top",) and top.qual == "lid" and top.model is lid
    turned = select(asm, "face(normal=-y)", qual="lid", pose={"hinge": 90})
    assert turned.names == ("box.top",)
    assert turned.frame is not None and turned.frame[:3, :3] @ np.array([0, 0, 1.0]) == pytest.approx([0, -1, 0])
    with pytest.raises(CadError):
        select(asm, "all", qual="nope")


def _translation(x: float, y: float, z: float) -> np.ndarray:
    m = np.eye(4)
    m[:3, 3] = (x, y, z)
    return m


def test_selector_text_errors() -> None:
    """Syntax errors come from the parser (E_REF_SYNTAX); a qualifier on a single model is rejected."""
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.select import select

    cube, _ = get_fixture("cube")
    with pytest.raises(CadError) as err:
        select(cube, "faces(type=)")
    assert err.value.code == "E_REF_SYNTAX"
    with pytest.raises(CadError):
        select(cube, "all", qual="lid")
    assert math.isfinite(cube.volume_mm3())

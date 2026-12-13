"""Segmentation of imported meshes (2.6), toolpath models (4.10.5) and the built-in intent kinds (4.10.1).

Segmentation counts: a box has 6 planar faces (90 deg between them); a 32-gon cylinder has a top, a bottom and one
wall (11.25 deg between wall facets <= 15 deg); an 8-gon prism has 45 deg between side facets, so at 15 deg it has
8 sides + 2 caps = 10 faces and at 50 deg 3.
"""

from __future__ import annotations

from pathlib import Path

import manifold3d as m3
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel import intents as builtin
from cad_for_ai.kernel.layers import LayerPlan
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.model import INTENT_KINDS, Intent, check_intent, intent_kind
from cad_for_ai.kernel.names import NameTable
from cad_for_ai.kernel.segment import segment, segment_labels
from cad_for_ai.kernel.toolpath import COLUMNS, FDM_COLUMNS, ToolpathModel


def unlabelled(m: m3.Manifold) -> MeshModel:
    verts, tris, _ = MeshModel.from_manifold(m, feature="tmp").arrays()
    return MeshModel.from_arrays(verts, tris)


def test_segment_counts_faces_by_dihedral_angle() -> None:
    cube = segment(unlabelled(m3.Manifold.cube((10, 10, 10), True)))
    assert cube.names.names() == [f"import.f{k}" for k in range(1, 7)]
    # numbering by centroid x, then y, then z: f1 is the -x side, f6 the +x side
    assert cube.face_props(cube.names.ids("import.f1")[0]).centroid_mm == pytest.approx((-5.0, 0.0, 0.0))
    assert cube.face_props(cube.names.ids("import.f6")[0]).centroid_mm == pytest.approx((5.0, 0.0, 0.0))
    cyl = segment(unlabelled(m3.Manifold.cylinder(20, 3, -1, 32, True)))
    assert len(cyl.names) == 3
    prism8 = unlabelled(m3.Manifold.cylinder(20, 3, -1, 8, True))
    assert len(segment(prism8).names) == 10
    assert len(segment(prism8, angle_deg=50.0).names) == 3
    ball = segment(unlabelled(m3.Manifold.sphere(10, 48)), feature="scan")
    assert ball.names.names() == ["scan.f1"]


def test_segment_splits_by_material_and_works_on_surfaces() -> None:
    model = unlabelled(m3.Manifold.cube((10, 10, 10), True))
    verts, tris, _ = model.arrays()
    surf = model.to_surface()
    seg = segment(surf)
    assert seg.kind == "surface" and len(seg.names) == 6
    labels = (verts[tris].mean(axis=1)[:, 2] > 4.9).astype(np.uint32) + 1  # top triangles get material 1
    names = NameTable({1: "import.body", 2: "import.lid"}, materials={1: 0, 2: 1})
    two = model.relabel(labels, names)
    out = segment(two)
    assert len(out.names) == 6
    top = [i for i, n in out.names.items() if out.names.material(i) == 1]
    assert len(top) == 1
    assert out.face_props(top[0]).centroid_mm == pytest.approx((0.0, 0.0, 5.0))
    flat_mats = np.zeros(len(tris), dtype=np.int64)
    flat_mats[np.flatnonzero(verts[tris].mean(axis=1)[:, 2] > 4.9)[0]] = 1  # one of the two top triangles
    assert len(np.unique(segment_labels(verts, tris, flat_mats))) == 7  # the top face splits in two
    with pytest.raises(CadError):
        segment(model, feature="Bad")


def fdm_cols(n_layers: int = 3) -> dict[str, np.ndarray]:
    """One extrusion move per layer from (0, 0) to (10, 0) at z = 0.2 k, and one travel back."""
    rows = []
    for k in range(n_layers):
        z = 0.2 * (k + 1)
        rows.append([k, 0, 0, 10, 0, z, z, 1, k, 0, 40, 1, 0.5, 0.45, 0.2])
        rows.append([k, 10, 0, 0, 0, z, z, 0, k, 0, 150, 0, 0, 0, 0])
    a = np.array(rows, dtype=float)
    return {c: a[:, i] for i, c in enumerate(COLUMNS + FDM_COLUMNS)}


def test_toolpath_model_columns_hash_and_storage(tmp_path: Path) -> None:
    tp = ToolpathModel(cols=fdm_cols(), header={"process": "fdm", "source": "test", "time_s": 12.0})
    assert len(tp) == 6 and tp.process == "fdm"
    assert tp.cols["layer"].dtype == np.dtype("<i4") and tp.cols["kind"].dtype == np.uint8
    assert tp.bbox() == ((0.0, 0.0, 0.2), (10.0, 0.0, 0.6000000000000001))
    assert tp.layers().tolist() == [0, 1, 2]
    tp.save(tmp_path / "tp")
    assert (tmp_path / "tp.json").exists()
    back = ToolpathModel.load(tmp_path / "tp")
    assert back.version_hash() == tp.version_hash()
    assert dict(back.header) == {"process": "fdm", "source": "test", "time_s": 12.0}
    plan = LayerPlan.from_toolpath(tp)
    assert plan.z_tops_mm == pytest.approx((0.2, 0.4, 0.6))
    assert plan.first_mm == pytest.approx(0.2) and plan.height_mm == pytest.approx(0.2)
    moved = tp.evolve(plate_transform=np.eye(4))
    assert moved.version_hash() != tp.version_hash()
    with pytest.raises(CadError):
        ToolpathModel(cols=fdm_cols(), header={"process": "milling"})
    short = dict(fdm_cols())
    del short["e_mm3"]
    with pytest.raises(CadError):
        ToolpathModel(cols=short, header={"process": "fdm"})


def test_builtin_intent_kinds_are_registered() -> None:
    assert set(builtin.BUILTIN_INTENT_KINDS) <= set(INTENT_KINDS)
    assert len(builtin.BUILTIN_INTENT_KINDS) == 20
    clearance = intent_kind("clearance")
    assert (clearance.targets, clearance.near_policy) == ("2", "fail")
    assert clearance.params["min_gap_mm"] == "mm"
    assert clearance.module == "cad_for_ai.kernel.intents"
    assert intent_kind("z_gap_layers").near_policy == "warn"
    assert intent_kind("envelope").near_policy == "fail" and intent_kind("keep_out").near_policy == "fail"
    assert intent_kind("assert").targets == "0"
    assert intent_kind("solid_zone").params["min_fill_ratio"] == "ratio"
    ok = Intent(id="hinge1_clearance", kind="clearance", targets=("a.f", "b.f"), params={"min_gap_mm": 0.35})
    assert check_intent(ok) == []
    bad = Intent(id="clearance_1", kind="clearance", targets=("a.f",), params={"gap": 1})
    assert len(check_intent(bad)) == 2

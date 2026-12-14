"""Unit tests of lib/fe/loads.py: face labels of the voxel faces, load vectors, fixtures and intents."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.model import Intent
from cad_for_ai.kernel.select import select
from cad_for_ai.lib.fe import loads as fe_loads
from cad_for_ai.lib.fe.grid import build_mesh, exposed_quads, model_grid
from cad_for_ai.testing import fixture_model


def _box_mesh() -> tuple[object, object, object, np.ndarray]:
    mesh, _ = fixture_model("box", x_mm=20, y_mm=10, z_mm=6)
    fem = build_mesh(model_grid(mesh, 1.0))
    quads = exposed_quads(fem)
    labels = fe_loads.label_quads(quads, fe_loads.surface_index(mesh, 0.5), 1.5)
    return mesh, fem, quads, labels


def test_every_voxel_face_takes_the_face_it_lies_on() -> None:
    """A 20 x 10 x 6 box on 1 mm voxels: each face gets exactly area / v^2 quads (top 200, side[+x] 60, ...),
    including the voxels along the box edges (the normal rule)."""
    mesh, _, _, labels = _box_mesh()
    counts = {mesh.names.name(int(lab)): int(n) for lab, n in zip(*np.unique(labels, return_counts=True))}
    assert counts == {
        "box.top": 200,
        "box.bottom": 200,
        "box.side[+x]": 60,
        "box.side[-x]": 60,
        "box.side[+y]": 120,
        "box.side[-y]": 120,
    }


def test_force_and_pressure_vectors() -> None:
    """A force spreads to its face's nodes and sums to F; a pressure p on the top gives -p A n = (0, 0, -p 200);
    on the whole closed surface it sums to zero."""
    mesh, fem, quads, labels = _box_mesh()
    surf = np.unique(quads.nodes.reshape(-1))
    top = fe_loads.resolve_target("box.top", select(mesh, "box.top"), fem, quads, labels, surf, mesh)
    f = fe_loads.apply_loads(fem, quads, [(top, fe_loads.Load(at="box.top", force_n=(1.0, -2.0, 3.0)))])
    assert f.reshape(-1, 3).sum(axis=0) == pytest.approx([1.0, -2.0, 3.0])
    fp = fe_loads.apply_loads(fem, quads, [(top, fe_loads.Load(at="box.top", pressure_mpa=0.5))])
    assert fp.reshape(-1, 3).sum(axis=0) == pytest.approx([0.0, 0.0, -100.0])
    whole = fe_loads.resolve_target("all", select(mesh, "all"), fem, quads, labels, surf, mesh)
    fa = fe_loads.apply_loads(fem, quads, [(whole, fe_loads.Load(at="all", pressure_mpa=0.5))])
    assert fa.reshape(-1, 3).sum(axis=0) == pytest.approx([0.0, 0.0, 0.0], abs=1e-9)


def test_fixtures_hold_the_chosen_dofs() -> None:
    """A roller in z on the bottom: only the z DOFs of its 21 x 11 nodes are held."""
    mesh, fem, quads, labels = _box_mesh()
    surf = np.unique(quads.nodes.reshape(-1))
    bottom = fe_loads.resolve_target("box.bottom", select(mesh, "box.bottom"), fem, quads, labels, surf, mesh)
    fixed = fe_loads.apply_fixtures(fem, [(bottom, "z")])
    assert int(fixed.sum()) == 21 * 11 and not fixed.reshape(-1, 3)[:, :2].any()
    with pytest.raises(CadError) as info:
        fe_loads.apply_fixtures(fem, [(bottom, "w")])
    assert info.value.code == "E_PARAM_TYPE"


def test_point_targets_take_the_nearest_surface_node() -> None:
    """point(10, 5, 6) is the box's top corner: one node at (10, 5, 6)."""
    mesh, fem, quads, labels = _box_mesh()
    surf = np.unique(quads.nodes.reshape(-1))
    sel = select(mesh, "point(10,5,6)")
    t = fe_loads.resolve_target("point(10,5,6)", sel, fem, quads, labels, surf, mesh)
    assert len(t.nodes) == 1 and fem.node_xyz[t.nodes[0]] == pytest.approx([10.0, 5.0, 6.0])


def test_load_parsing() -> None:
    """Load dicts: quantity strings convert ("1 kN" -> 1000 N); both or neither of force_n / pressure_mpa,
    unknown keys, a missing 'at' and a 'case' key (explicit loads all act together) are E_PARAM_TYPE on loads; a
    near key gets did_you_mean and a retry with the key renamed."""
    (load,) = fe_loads.parse_loads([{"at": "box.top", "force_n": [0, 0, "-1 kN"]}])
    assert load.force_n == (0.0, 0.0, -1000.0)
    for bad in (
        [{"at": "box.top"}],
        [{"at": "box.top", "force_n": [0, 0, 1], "pressure_mpa": 1}],
        [{"at": "box.top", "force": [0, 0, 1]}],
        [{"force_n": [0, 0, 1]}],
        [{"at": "box.top", "force_n": [0, 1]}],
        [{"at": "box.top", "force_n": [0, 0, 1], "case": "b"}],
    ):
        with pytest.raises(CadError) as info:
            fe_loads.parse_loads(bad)
        assert info.value.code == "E_PARAM_TYPE" and info.value.param == "loads"
    with pytest.raises(CadError) as info:
        fe_loads.parse_loads([{"at": "box.top", "force": [0, 0, 1]}])
    assert info.value.did_you_mean == ("force_n",)
    assert info.value.retry == {"loads": [{"at": "box.top", "force_n": [0, 0, 1]}]}


def test_fixture_objects_carry_their_dofs() -> None:
    """Plain refs hold x, y and z; {"at": ref, "dofs": "zx"} holds z and x (letters sorted); other letters, repeats,
    a missing 'at' or unknown keys are E_PARAM_TYPE on fixtures."""
    got = fe_loads.parse_fixtures(["box.top", {"at": "box.bottom", "dofs": "zx"}])
    assert got == [fe_loads.Fixture(at="box.top", dofs="xyz"), fe_loads.Fixture(at="box.bottom", dofs="xz")]
    for bad in (
        [{"at": "box.top", "dofs": "w"}],
        [{"at": "box.top", "dofs": "zz"}],
        [{"dofs": "z"}],
        [{"at": "a", "dof": "z"}],
    ):
        with pytest.raises(CadError) as info:
            fe_loads.parse_fixtures(bad)
        assert info.value.code == "E_PARAM_TYPE" and info.value.param == "fixtures"


def test_clamps_are_singular_at_their_rim_and_rollers_are_not() -> None:
    """The 20 x 10 x 6 box on 1 mm voxels: the bottom held in x, y and z is singular along its rim (the 2 (21 + 11) - 4
    = 60 perimeter nodes); held in z only (a roller, the normal DOF) it is smooth; a point support is singular at
    its node."""
    mesh, fem, quads, labels = _box_mesh()
    surf = np.unique(quads.nodes.reshape(-1))
    bottom = fe_loads.resolve_target("box.bottom", select(mesh, "box.bottom"), fem, quads, labels, surf, mesh)
    rim = fe_loads.clamp_nodes(quads, [(bottom, "xyz")], fem.n_nodes)
    assert int(rim.sum()) == 60 and np.allclose(fem.node_xyz[rim, 2], 0.0)
    assert not fe_loads.clamp_nodes(quads, [(bottom, "z")], fem.n_nodes).any()
    sel = select(mesh, "point(10,5,6)")
    corner = fe_loads.resolve_target("point(10,5,6)", sel, fem, quads, labels, surf, mesh)
    assert corner.concentrated and fe_loads.clamp_nodes(quads, [(corner, "z")], fem.n_nodes).sum() == 1


def test_thin_plate_walls_keep_their_labels() -> None:
    """A 60 x 40 plate two voxels thick (0.625 mm at voxel 0.3125) with a d10 hole: the 12 nearest surface samples of
    a hole-wall voxel face can all lie on the large top and bottom faces; the second look (96 samples) and the
    neighbour fallback leave no voxel face unlabelled and give the hole's faces the hole wall's label."""
    import manifold3d as m3d

    from cad_for_ai.kernel.mesh import MeshModel

    v = 0.3125
    box = MeshModel.from_manifold(
        m3d.Manifold.cube((60, 40, 2 * v), center=True), feature="plate", roles_by_normal=True
    )
    pin = MeshModel.from_manifold(m3d.Manifold.cylinder(8 * v, 5, 5, 256, center=True), feature="hole", role="wall")
    plate = box.boolean(pin, "cut", feature="cut1", expect_bodies=1)
    fem = build_mesh(model_grid(plate, v))
    quads = exposed_quads(fem)
    labels = fe_loads.label_quads(quads, fe_loads.surface_index(plate, v / 2), 1.5 * v)
    assert (labels >= 0).all()
    near_hole = (np.hypot(quads.center[:, 0], quads.center[:, 1]) < 5.0 + v) & (quads.direction < 4)
    assert {plate.names.name(int(x)) for x in np.unique(labels[near_hole])} == {"hole.wall"}


def test_intents_give_fixtures_and_the_first_load_case() -> None:
    """Fixture intents (with dofs) and load intents: the case-less case is solved first; case-less fixtures hold in
    every case; the load targets join with '+'."""
    mesh, _ = fixture_model("box", x_mm=20, y_mm=10, z_mm=6)
    model = mesh.evolve(
        intents=(
            Intent("hold", "fixture", ("box.bottom",), {"dofs": "z"}),
            Intent("push", "load", ("box.top", "box.side[+x]"), {"force_n": [0, 0, -5]}),
            Intent("pull", "load", ("box.top",), {"force_n": [0, 0, 5], "case": "b"}),
        )
    )
    fixtures, loads, cases, case = fe_loads.from_intents(model)
    assert cases == ["", "b"] and case == ""
    assert fixtures == [fe_loads.Fixture(at="box.bottom", dofs="z")]
    assert loads == [fe_loads.Load(at="box.top+box.side[+x]", force_n=(0.0, 0.0, -5.0))]

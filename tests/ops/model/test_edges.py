"""model.edges acceptance (ARCHITECTURE.md 8.9): edges with ref, type, length, radius, convexity, dihedral."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.ops.model import edges as _edges  # noqa: F401 - registers model.edges
from cad_for_ai.testing import approx, call


def _rows(res):
    cols = res.data["edges"]["cols"]
    return {r[0]: dict(zip(cols, r)) for r in res.data["edges"]["rows"]}


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_cube_edges_both_kernels(kernel: str) -> None:
    """A cube's 12 edges are 10 mm lines with 90 deg between the face normals, all convex."""
    res = call("model.edges", model=f"fixture:cube:kernel={kernel}")
    rows = _rows(res)
    assert res.data["n"] == 12
    for r in rows.values():
        assert r["type"] == "line" and r["length_mm"] == approx(10.0)
        assert r["dihedral_deg"] == approx(90.0) and r["convex"] is True


def test_cylinder_rims_mesh() -> None:
    """The mesh cylinder's rims are circles r 5 (fitted), convex at 90 deg."""
    rows = _rows(call("model.edges", model="fixture:cylinder", select="edges(type=circle)"))
    assert len(rows) == 2
    assert all(
        r["r_mm"] == approx(5.0) and r["convex"] is True and r["dihedral_deg"] == approx(90.0) for r in rows.values()
    )


@pytest.mark.brep
def test_bracket_edges_and_limit() -> None:
    """Bracket: 27 edges; the fillet blends meet the plate's sides tangentially (dihedral 0, convexity null); the
    hole's rim is a circle r 5 of length 10 pi; limit shows 4 rows of n 27."""
    res = call("model.edges", model="fixture:bracket", limit=4)
    assert res.data["n"] == 27 and len(res.data["edges"]["rows"]) == 4
    rows = _rows(call("model.edges", model="fixture:bracket", limit=100))
    rim = rows["hole.wall[0]^plate.end"]
    assert rim["type"] == "circle" and rim["r_mm"] == approx(5.0) and rim["length_mm"] == approx(10 * math.pi)
    tangent = [r for k, r in rows.items() if "round.blend" in k and r["type"] == "line"]
    assert tangent and all(r["dihedral_deg"] == approx(0.0, abs=1e-6) and r["convex"] is None for r in tangent)


def test_assembly_lists_every_part() -> None:
    """model.edges with its default selector on an assembly lists every part's edges with part-qualified refs (two
    cubes: 24 rows, 12 per part), as model.faces does; a selector of faces is E_PARAM_TYPE naming param select."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.asm import AsmModel, PartRef
    from cad_for_ai.kernel.fixtures import get_fixture

    cube, _ = get_fixture("cube")
    asm = AsmModel(
        parts={"a": PartRef(cube.version_hash(), "a@v1"), "b": PartRef(cube.version_hash(), "b@v1")}
    ).with_parts({"a": cube, "b": cube})
    res = call("model.edges", model=asm, limit=30)
    refs = [r[0] for r in res.data["edges"]["rows"]]
    assert (
        res.data["n"] == 24
        and sum(r.startswith("a/") for r in refs) == 12
        and sum(r.startswith("b/") for r in refs) == 12
    )
    with pytest.raises(CadError) as info:
        call("model.edges", model="fixture:cube", select="faces(all)")
    assert info.value.code == "E_PARAM_TYPE" and info.value.param == "select"

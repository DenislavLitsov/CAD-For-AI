"""Unit tests of lib/part/roles.py (sketch edge keys, tool-face renaming, role tables) and lib/part/failures.py
(retry values, the max-radius bisection, kernel error mapping, result checks)."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.part import failures, roles


def test_entity_key_reads_key_then_name_then_id() -> None:
    """The side key of a sketch entity is its "key" (sketch.* ops write it), else its "name", when that is a word
    ([a-z][a-z0-9_]*); else its id."""
    assert roles.entity_key({"id": "e1", "type": "line", "key": "n"}) == "n"
    assert roles.entity_key({"id": "e1", "type": "line", "name": "top"}) == "top"
    assert roles.entity_key({"id": "e2", "type": "line", "key": "s", "name": "other"}) == "s"
    assert roles.entity_key({"id": "e3", "type": "line", "key": "Not A Word"}) == "e3"
    assert roles.entity_key({"id": "e4", "type": "line", "key": "", "name": "w"}) == "w"
    assert roles.entity_key({"id": "e5", "type": "circle"}) == "e5"


def test_copy_names_of_patterns_and_mirrors() -> None:
    """Pattern copies keep the role and append the copy index to the key (cyl.wall -> pat.wall[2], box.side[+x] ->
    pat.side[+x,2]); a mirror image takes the whole old name as its key (hole.wall[0] -> mir.mirror[hole.wall[0]]);
    split suffixes ~k are dropped from the base."""
    assert roles.copy_name("cyl.wall", "pat", copy=2) == "pat.wall[2]"
    assert roles.copy_name("box.side[+x]", "pat", copy=2) == "pat.side[+x,2]"
    assert roles.copy_name("hole.wall[0]", "mir", role="mirror") == "mir.mirror[hole.wall[0]]"
    assert roles.copy_name("plate.end~2", "pat", copy=0) == "pat.end[0]"


def test_role_table_rejects_bad_roles() -> None:
    """Roles match [a-z][a-z0-9_]*: anything else is an internal error, never a silent bad name."""
    table = roles.RoleTable()
    with pytest.raises(CadError) as info:
        table.add(object(), "Side")
    assert info.value.code == "E_INTERNAL"
    assert len(table) == 0


@pytest.mark.brep
def test_role_table_looks_faces_up_by_identity() -> None:
    """A RoleTable answers the faces it holds (IsSame) and passes the others to its fallback."""
    import build123d as bd

    faces = [f.wrapped for f in bd.Box(1, 2, 3).faces()]
    table = roles.RoleTable(fallback=roles.constant("other"))
    table.add(faces[0], "top")
    table.add_all(faces[1:3], "side", "k")
    assert table(0, faces[0], None) == ("top", None)
    assert table(1, faces[2], None) == ("side", "k")
    assert table(5, faces[5], None) == ("other", None)
    assert roles.RoleTable()(5, faces[5], None) is None


def test_retry_value_is_below_the_limit() -> None:
    """0.95 x limit rounded down to 0.001: 2.5 -> 2.375, 1.0001 -> 0.950, 0.0004 -> 0.0; never above the limit."""
    assert failures.retry_value(2.5) == 2.375
    assert failures.retry_value(1.0001) == 0.95
    assert failures.retry_value(0.0004) == 0.0
    for limit in (0.013, 0.7, 3.33333, 12.0):
        assert failures.retry_value(limit) <= 0.95 * limit


def test_max_radius_bisects_to_the_tolerance() -> None:
    """works(r) = r <= 3.21 on [0, 10]: the bisection ends within tol 0.01 below 3.21 and calls `check` before every
    trial (a cancellation point)."""
    calls: list[int] = []
    r = failures.max_radius(lambda v: v <= 3.21, hi=10.0, tol_mm=0.01, check=lambda: calls.append(1))
    assert 3.2 <= r <= 3.21
    assert len(calls) == 10  # ceil(log2(10 / 0.01)) = 10 halvings
    assert failures.max_radius(lambda v: False, lo=0.5, hi=1.0) == 0.5


def test_kernel_errors_become_coded_errors() -> None:
    """A kernel exception inside the block is E_GEOM_OP_FAILED "<what> failed: <first line>" with the fix, param and
    retry given; a CadError passes through unchanged."""
    retry = {"radius_mm": 1.0}
    with (
        pytest.raises(CadError) as info,
        failures.kernel_errors("filleting", "smaller", param="radius_mm", retry=retry),
    ):
        raise RuntimeError("BRep_API: command not done\nmore")
    assert info.value.code == "E_GEOM_OP_FAILED"
    assert info.value.msg == "filleting failed: BRep_API: command not done"
    assert (info.value.fix, info.value.param, info.value.retry) == ("smaller", "radius_mm", {"radius_mm": 1.0})
    with pytest.raises(CadError) as info, failures.kernel_errors("x", "y"):
        raise CadError("E_PARAM_RANGE", "bad", "fix it", param="d_mm")
    assert info.value.code == "E_PARAM_RANGE"


@pytest.mark.brep
def test_check_result_needs_a_valid_solid() -> None:
    """A box passes and comes back as its TopoDS shape; a lone face has no solid (E_GEOM_EMPTY) unless solid=False;
    two disjoint boxes count 2 solids."""
    import build123d as bd

    box = bd.Box(1, 2, 3)
    assert failures.check_result(box, "box", "fix").IsSame(box.wrapped)
    face = bd.Rectangle(2, 3).face()
    with pytest.raises(CadError) as info:
        failures.check_result(face, "face", "fix")
    assert info.value.code == "E_GEOM_EMPTY"
    assert failures.check_result(face, "face", "fix", solid=False).IsSame(face.wrapped)
    two = bd.Compound([bd.Box(1, 1, 1), bd.Pos(5, 0, 0) * bd.Box(1, 1, 1)])
    assert failures.count_solids(two.wrapped) == 2

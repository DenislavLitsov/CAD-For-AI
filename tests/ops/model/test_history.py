"""model.history acceptance (ARCHITECTURE.md 8.9): stored versions, oldest first."""

from __future__ import annotations

import pytest

import cad_for_ai
from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.model import history as _history  # noqa: F401 - registers model.history
from cad_for_ai.testing import call


def test_versions_in_order() -> None:
    """Two saves of a model give v1 and v2 with their hashes (8 hex) and kinds; any version lists the history."""
    from cad_for_ai.kernel.fixtures import get_fixture

    cube, _ = get_fixture("cube")
    box, _ = get_fixture("box")
    cad_for_ai.save(cube, "thing")
    cad_for_ai.save(box, "thing")
    res = call("model.history", model="thing@v1")
    rows = res.data["versions"]["rows"]
    assert [r[0] for r in rows] == [1, 2] and [r[2] for r in rows] == ["mesh", "mesh"]
    assert rows[0][1] == cube.version_hash()[:8] and rows[1][1] == box.version_hash()[:8]
    assert res.data["versions"]["cols"] == ["v", "hash", "kind", "op", "result", "time"]


def test_fixtures_and_files_have_none() -> None:
    """Fixtures have no stored versions; an unknown name is E_REF_NOT_FOUND."""
    assert call("model.history", model="fixture:cube").data["versions"]["rows"] == []
    with pytest.raises(CadError) as info:
        call("model.history", model="nothing_here")
    assert info.value.code == "E_REF_NOT_FOUND"


def test_times_are_whole_seconds() -> None:
    """The time column holds whole seconds since 1970 (an int renders exactly; a float kept 4 significant digits,
    so every version read 1797000000): two saves give non-decreasing times within a minute of now."""
    import time

    from cad_for_ai.kernel.fixtures import get_fixture

    cube, _ = get_fixture("cube")
    box, _ = get_fixture("box")
    cad_for_ai.save(cube, "timed")
    cad_for_ai.save(box, "timed")
    rows = call("model.history", model="timed").data["versions"]["rows"]
    times = [r[5] for r in rows]
    assert all(isinstance(t, int) and not isinstance(t, bool) for t in times)
    assert times[0] <= times[1] and abs(times[1] - time.time()) < 60
    from cad_for_ai.testing import envelope

    env = envelope("model.history", model="timed", detail="full")
    assert [r[5] for r in env["data"]["versions"]["rows"]] == times

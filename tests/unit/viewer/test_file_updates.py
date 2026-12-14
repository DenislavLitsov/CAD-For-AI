"""File identity checks that do not require a geometry subprocess."""

import os

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import fixture_model
from cad_for_ai.viewer import worker
from cad_for_ai.viewer.project import file_list


def test_file_identity_tracks_in_place_overwrites_and_replacements(tmp_path):
    source = tmp_path / "part.stl"
    source.write_bytes(b"first")
    (first,) = file_list(tmp_path)
    assert first["bytes"] == 5 and first["path"] == source.name and isinstance(first["generation"], str)
    assert file_list(tmp_path, source) == [first]
    ts = source.stat().st_mtime_ns + 2_000_000_000
    source.write_bytes(b"other")
    os.utime(source, ns=(ts, ts))
    (second,) = file_list(tmp_path)
    assert first["generation"] != second["generation"]
    replacement = tmp_path / "new.stl"
    replacement.write_bytes(b"third")
    os.utime(replacement, ns=(ts, ts))
    replacement.replace(source)
    (third,) = file_list(tmp_path)
    assert third["bytes"] == second["bytes"] == first["bytes"]
    assert third["generation"] != second["generation"]
    source.unlink()
    assert file_list(tmp_path, source) == []


@pytest.mark.parametrize("job", ["measure", "section", "props"])
def test_worker_checks_actual_import_even_after_http_validation(tmp_path, monkeypatch, job):
    # Simulate the file being swapped after Project.inspect has approved its metadata.
    model, _ = fixture_model("cube")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(worker, "_import", lambda *_: (model, []))
    with pytest.raises(CadError, match="E_VIEW_STALE_REV"):
        worker.dispatch({"root": str(tmp_path), "file": "changed.stl", "job": job, "args": {"expected": "0" * 64}})
    assert not list(tmp_path.iterdir())

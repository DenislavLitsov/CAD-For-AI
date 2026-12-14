"""Run a real watcher and geometry workers while replacing an open file on disk."""

import io
import json
import os

import pytest

from cad_for_ai.testing import fixture_model
from cad_for_ai.viewer.jobs import ViewerError
from cad_for_ai.viewer.server import Server

pytestmark = pytest.mark.integration


def tetrahedron(width: int) -> bytes:
    vertices = ["0 0 0", f"{width} 0 0", "0 1 0", "0 0 1"]
    triangles = ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3))
    facets = [
        "facet normal 0 0 0\nouter loop\n" + "".join(f"vertex {vertices[i]}\n" for i in t) + "endloop\nendfacet\n"
        for t in triangles
    ]
    return ("solid part\n" + "".join(facets) + "endsolid part\n").encode()


@pytest.mark.parametrize("standalone", [True, False])
def test_watcher_reloads_equal_length_geometry(ws, standalone):
    file = ws.root / "example.stl"
    file.write_bytes(tetrahedron(1))
    other = ws.root / "private.stl"
    other.write_bytes(tetrahedron(3))
    with Server(file if standalone else ws.root) as server:
        project = server.project

        def generation():
            return next((row["generation"] for row in project.files if row["path"] == file.name), None)

        initial = generation()
        assert initial
        if standalone:
            assert [r["path"] for r in project.snapshot()["files"]] == [file.name]
        current = {"file": file.name}
        original = project.view(current)
        query = {**current, "expected": original["hash"], "axis": "z", "level_mm": 0.5}
        assert project.inspect("section", query)["area_mm2"] == pytest.approx(0.125)
        changed = ws.root / "replacement.tmp"
        changed.write_bytes(tetrahedron(2))
        stamp = file.stat()
        os.utime(changed, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        assert changed.stat().st_size == file.stat().st_size
        assert changed.stat().st_mtime_ns == file.stat().st_mtime_ns
        with project.condition:
            seq = project.seq
            changed.replace(file)
            assert project.condition.wait_for(
                lambda: (
                    generation() not in (None, initial)
                    and any(n > seq and event["ev"] == "files" for n, event in project.events)
                ),
                timeout=7,
            )
        for job in ("measure", "section", "props"):
            with pytest.raises(ViewerError) as err:
                project.inspect(job, query)
            assert err.value.status == 409 and err.value.error["code"] == "E_VIEW_STALE_REV"
        updated = project.view(current)
        assert updated["hash"] != original["hash"]
        fresh = {**query, "expected": updated["hash"]}
        assert project.inspect("section", fresh)["area_mm2"] == pytest.approx(0.25)
        index = json.loads(project.blobs[updated["index"].split("/")[-1]].read_bytes())
        ref = index["faces"]["rows"][0][0]
        for job in ("measure", "props"):
            reply = project.inspect(job, {**fresh, "refs": [ref]})
            assert reply["items"][0]["ref"] == ref
        if standalone:
            with project.condition:
                file.unlink()
                assert project.condition.wait_for(lambda: not project.files, timeout=7)
                file.write_bytes(tetrahedron(3))
                assert project.condition.wait_for(lambda: bool(generation()), timeout=7)
            assert [r["path"] for r in project.snapshot()["files"]] == [file.name]


def test_uploaded_file_needs_displayed_hash_and_named_models_still_work(ws):
    ws.save(fixture_model("cube")[0], "sample", op="test", result=None)
    with Server(ws.root) as server:
        project = server.project
        content = tetrahedron(2)
        token = project.upload("import.stl", io.BytesIO(content), len(content))
        opened = project.view(token)
        query = {**token, "axis": "z", "level_mm": 0.5}
        for fields in ({}, {"expected": None}, {"expected": "bad"}):
            with pytest.raises(ValueError, match="displayed geometry hash"):
                project.inspect("section", {**query, **fields})
        assert project.inspect("section", {**query, "expected": opened["hash"]})["area_mm2"] == pytest.approx(0.25)
        body = {"model": "sample", "v": 1, "refs": ["cube.top"]}
        assert project.inspect("measure", body)["items"][0]["area_mm2"] == pytest.approx(100)

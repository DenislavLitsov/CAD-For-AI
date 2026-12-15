"""Layer previews stay scoped to the viewer. Only an explicit save writes a project folder."""

import json
import struct
from concurrent.futures import ThreadPoolExecutor

import pytest

from cad_for_ai.testing import fixture_model
from cad_for_ai.viewer import toolpath_review as review
from cad_for_ai.viewer.jobs import ViewerError
from cad_for_ai.viewer.project import Project


def _preview(cache, folder, **source):
    dest = folder / "review"
    dest.mkdir(parents=True)
    (dest / "source.stl").write_bytes(b"fixture")
    (dest / "index.json").write_text(
        json.dumps(
            {
                "layers": [{"moves": 1, "start": 0}, {"moves": 1, "start": 24}],
                "fill": {"verdict": "incomplete", "compared": 0},
            }
        )
    )
    (dest / "paths.bin").write_bytes(struct.pack("<12f", *range(12)))
    output = folder / "file.gcode"
    output.write_bytes(b"; test")
    return cache.retain(output, source, {"layers": 2})


def test_preview_is_local_bounded_and_reads_individual_layers(tmp_path):
    cache = review.Reviews(tmp_path)
    token = _preview(cache, tmp_path / "old")
    assert cache.layer(token, 1) == struct.pack("<6f", *range(6, 12))
    for bad in ("..", "a" * 32, None, [], token + "/0"):
        with pytest.raises(ViewerError, match="expired"):
            cache.summary(bad)
    for index in (-1, 2):
        with pytest.raises(ValueError):
            cache.layer(token, index)
    with pytest.raises(ViewerError, match="expired"):
        review.Reviews(tmp_path).summary(token)
    paths = cache.entries[token].folder / "paths.bin"
    paths.write_bytes(b"short")
    with pytest.raises(ViewerError, match="Incomplete"):
        cache.layer(token, 0)
    for i in range(review._MAX_REVIEWS):
        _preview(cache, tmp_path / str(i))
    assert not paths.parent.exists()
    with pytest.raises(ViewerError, match="expired"):
        cache.summary(token)


@pytest.fixture
def pinned(ws):
    model, _ = fixture_model("cube", size_mm=8)
    saved = ws.save(model, "foot", op="test", result=None)
    project = Project(ws.root)
    try:
        yield project, {"model": "foot", "v": 1, "expected": saved.hash, "part": "foot", "pose": {"lid": 42}}
    finally:
        project.close()


def test_two_tabs_save_one_complete_handoff(pinned):
    project, source = pinned
    cache = project.reviews
    token = _preview(cache, project.temp / "first", **source)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(lambda _: cache.save(project, token), (1, 2))
    assert first == second
    dest = project.root / first["folder"]
    assert sorted(p.name for p in dest.iterdir()) == ["preview.gcode", "report.json", "source.stl"]
    record = json.loads((dest / "report.json").read_bytes())
    assert record["source"] == source
    assert record["fill"]["verdict"] == "incomplete"
    assert record["units"] == "mm"


def test_comparison_requires_exact_revision_part_and_pose(pinned):
    project, source = pinned
    cache = project.reviews
    first = _preview(cache, project.temp / "first", **source)
    for field, value in (("pose", {"lid": 43}), ("part", "lid"), ("v", 2)):
        _preview(cache, project.temp / field, **{**source, field: value})
    assert cache.summary(first)["alternatives"] == []
    second = _preview(cache, project.temp / "second", **source)
    third = _preview(cache, project.temp / "third", **source)
    assert cache.summary(third)["alternatives"] == [
        {"output": {"layers": 2}, "fill": {"verdict": "incomplete", "compared": 0}}
    ]
    assert second not in json.dumps(cache.summary(third))


@pytest.mark.parametrize("reason", ["read-only", "file", "missing", "changed", "collision", "disk full"])
def test_protect_project_and_clean_incomplete_save(pinned, reason, monkeypatch):
    project, source = pinned
    if reason == "read-only":
        project.read_only = True
    elif reason == "file":
        source = {"file": "import.stl"}
    elif reason == "missing":
        source["model"] = "missing"
    elif reason == "changed":
        source["expected"] = "0" * 64
    cache = project.reviews
    token = _preview(cache, project.temp / "only", **source)
    dest = project.root / f"slice-foot-v1-{token[:10]}"
    if reason == "collision":
        dest.mkdir()
        (dest / "source.stl").write_bytes(b"existing")
    if reason == "disk full":

        def fail(*args):
            raise OSError(28, "disk full")

        monkeypatch.setattr(review.shutil, "copyfile", fail)
    with pytest.raises(OSError if reason == "disk full" else ViewerError):
        cache.save(project, token)
    assert not list(project.root.glob(".slice-*"))
    assert cache.summary(token)["saved"] is None
    if reason == "collision":
        assert (dest / "source.stl").read_bytes() == b"existing"
    else:
        assert not dest.exists()


def test_limit_total_scratch_bytes(tmp_path, monkeypatch):
    cache = review.Reviews(tmp_path)
    first = _preview(cache, tmp_path / "one")
    monkeypatch.setattr(review, "_MAX_BYTES", cache.entries[first].size)
    assert _preview(cache, tmp_path / "two")
    assert first not in cache.entries
    monkeypatch.setattr(review, "_MAX_BYTES", 10)
    assert _preview(cache, tmp_path / "three") is None

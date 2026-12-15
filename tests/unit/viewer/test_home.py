"""Per-user viewer state. The global fixture redirects all state and config paths."""

from __future__ import annotations

import base64
import json
import struct
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from cad_for_ai.core import paths
from cad_for_ai.serve.keyfile import owner_only
from cad_for_ai.viewer import home

PREFIX = "data:image/png;base64,"


def _chunk(tag, payload=b""):
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload))


def _png(width=320, height=200, pixels=None, extra=b""):
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    if pixels is None:
        pixels = zlib.compress((b"\0" + b"\x0e\x4c\x8c" * width) * height)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + extra + _chunk(b"IDAT", pixels) + _chunk(b"IEND")


def _url(raw: bytes) -> str:
    return PREFIX + base64.b64encode(raw).decode("ascii")


def _folder(parent: Path, name: str) -> Path:
    path = parent / name
    path.mkdir()
    return path.resolve()


def test_defaults_and_settings_are_local():
    file = paths.config_dir() / "viewer" / "prefs.json"
    assert home.recent() == [] and home.prefs() == {"theme": "system", "shortcuts": True}
    assert not file.exists()
    assert home.preferences({"theme": "dark"}) == {"theme": "dark", "shortcuts": True}
    assert home.preferences({"shortcuts": False}) == {"theme": "dark", "shortcuts": False}
    assert home.preferences({"theme": "light"}) == {"theme": "light", "shortcuts": False}
    assert home.preferences({}) == home.prefs()
    assert json.loads(file.read_text()) == home.prefs() and owner_only(file)
    file.write_text('{"theme":"dark","path":"private"}', encoding="utf-8")
    assert home.prefs() == {"theme": "system", "shortcuts": True}
    file.write_text("{", encoding="utf-8")
    assert home.prefs() == {"theme": "system", "shortcuts": True}


@pytest.mark.parametrize(
    "bad",
    [
        None,
        [],
        {"theme": "auto"},
        {"theme": None},
        {"theme": []},
        {"shortcuts": 1},
        {"shortcuts": "false"},
        {"mouse": "unknown"},
        {"mouse": True},
        {"mouse": []},
        {"theme": "system", "command": "echo"},
    ],
)
def test_bad_preference_preserves_last_good_value(bad):
    home.preferences({"theme": "dark"})
    with pytest.raises(ValueError):
        home.preferences(bad)
    assert home.prefs() == {"theme": "dark", "shortcuts": True}


def test_mouse_preferences_are_optional_and_keep_display_settings():
    home.preferences({"theme": "dark", "shortcuts": False})
    for mode in ("orbit", "middle", "pan"):
        expected = {"theme": "dark", "shortcuts": False, "mouse": mode}
        assert home.preferences({"mouse": mode}) == expected
        assert home.prefs() == expected


def test_remember_promotes_without_touching_project(tmp_path):
    a = _folder(tmp_path, "Plate ø 8")
    b = _folder(tmp_path, "Gear assembly")
    now = time.time()
    first = home.remember(a)
    second = home.remember(b)
    latest, older = home.recent()
    assert latest["id"] == second
    assert older == {
        "id": first,
        "path": a.as_posix(),
        "name": a.name,
        "pinned": False,
        "available": True,
        "thumbnail": None,
        "time": older["time"],
    }
    assert now <= older["time"] <= latest["time"] <= time.time()
    home.pin(first, True)
    assert [r["id"] for r in home.recent()] == [first, second]
    home.pin(first, False)
    assert [r["id"] for r in home.recent()] == [second, first]
    assert home.remember(a) == first
    assert [r["id"] for r in home.recent()] == [first, second]
    assert home.resolve_recent(first) == a
    assert owner_only(paths.state_dir() / "viewer" / "recent.json")
    assert not list(a.iterdir()) and not list(b.iterdir())


def test_rename_and_replacement_are_identity_checked(tmp_path):
    original = _folder(tmp_path, "Original")
    saved = home.remember(original)
    home.pin(saved, True)
    home.thumbnail(original, _url(_png()))
    (original / "user.stl").write_text("ordinary file edit")
    assert home.resolve_recent(saved) == original
    moved = original.rename(tmp_path / "Moved")
    assert not home.recent()[0]["available"]
    with pytest.raises(FileNotFoundError):
        home.resolve_recent(saved)
    assert home.remember(moved) == saved
    assert home.resolve_recent(saved) == moved and home.recent()[0]["pinned"]
    assert home.recent()[0]["thumbnail"] == _url(_png())
    moved.rename(original)
    moved.mkdir()
    with pytest.raises(FileNotFoundError):
        home.resolve_recent(saved)
    replacement = home.remember(moved)
    assert replacement != saved
    assert home.recent()[0]["thumbnail"] is None
    assert not home.recent()[0]["pinned"]
    with pytest.raises(FileNotFoundError):
        home.resolve_recent(saved)
    assert not list((paths.state_dir() / "viewer" / "thumbs").glob("*.png"))


def test_cap_eviction_pin_clear_and_delayed_thumbnail(tmp_path):
    first = _folder(tmp_path, "first")
    second = _folder(tmp_path, "second")
    oldest = home.remember(first)
    home.pin(oldest, True)
    victim = home.remember(second)
    preview = _url(_png())
    home.thumbnail(first, preview)
    home.thumbnail(second, preview)
    folder = paths.state_dir() / "viewer" / "thumbs"
    assert owner_only(folder / (oldest + ".png"))
    assert len(list(folder.glob("*.png"))) == 2
    for i in range(19):
        home.remember(_folder(tmp_path, str(i)))
    rows = home.recent()
    assert len(rows) == 20 and rows[0]["id"] == oldest and rows[1]["name"] == "18"
    assert victim not in {r["id"] for r in rows}
    assert len(list(folder.glob("*.png"))) == 1
    home.forget(oldest)
    home.thumbnail(first, preview)
    assert len(home.recent()) == 19 and not list(folder.glob("*.png"))
    last = Path(rows[1]["path"])
    home.thumbnail(last, preview)
    assert home.recent()[0]["thumbnail"] == preview
    home.forget("all")
    home.thumbnail(last, preview)
    assert home.recent() == [] and not list(folder.glob("*.png"))


def test_untrusted_or_damaged_history_and_thumbnail(tmp_path):
    path = _folder(tmp_path, "project")
    key = home.remember(path)
    home.thumbnail(path, _url(_png()))
    state = paths.state_dir() / "viewer"
    image = state / "thumbs" / (key + ".png")
    image.write_bytes(_png() + b"unexpected data")
    assert home.recent()[0]["thumbnail"] is None
    history = state / "recent.json"
    content = json.loads(history.read_text())
    content["projects"][0]["path"] = tmp_path.resolve().as_posix()
    history.write_text(json.dumps(content))
    assert home.recent() == []
    with pytest.raises(FileNotFoundError):
        home.resolve_recent(key)
    history.write_text("invalid")
    home.forget("all")
    assert not image.exists() and not home.recent()


def test_preview_does_not_store_text_metadata(tmp_path):
    root = _folder(tmp_path, "project")
    home.remember(root)
    tagged = _png(extra=_chunk(b"tEXt", b"Comment\x00private project title"))
    home.thumbnail(root, _url(tagged))
    assert home.recent()[0]["thumbnail"] == _url(_png())
    with pytest.raises(ValueError):
        home.thumbnail(root, _url(_png(extra=_chunk(b"tEXt", b"test")[:-1] + b"0")))
    with pytest.raises(ValueError):
        home.thumbnail(root, _url(_png(extra=_chunk(b"acTL", struct.pack(">II", 1, 1)))))


def test_redirected_thumbnail_directory_never_deletes_external_files(tmp_path):
    root = _folder(tmp_path, "project")
    key = home.remember(root)
    folder = _folder(tmp_path, "unrelated")
    outside = folder / (key + ".png")
    outside.write_bytes(b"untouched")
    try:
        (paths.state_dir() / "viewer" / "thumbs").symlink_to(folder, target_is_directory=True)
    except OSError:
        pytest.skip("This OS requires extra privileges to create directory symlinks.")
    with pytest.raises(ValueError):
        home.thumbnail(root, _url(_png()))
    with pytest.raises(ValueError):
        home.forget("all")
    assert outside.read_bytes() == b"untouched"


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        0,
        "data:image/jpeg;base64,xyz",
        PREFIX + "%%%",
        _url(_png(319)),
        _url(_png(height=199)),
        _url(_png()[:-8]),
        _url(_png() + b"trailing"),
        _url(_png()[:-6] + b"broken"),
        _url(_png(pixels=b"not a zlib stream")),
        _url(_png(pixels=zlib.compress(b"partial"))),
        _url(b"x" * (256 * 1024 + 1)),
    ],
    ids=[
        "null",
        "number",
        "jpeg",
        "base64",
        "width",
        "height",
        "truncated",
        "trailing",
        "checksum",
        "bad-compression",
        "incomplete-pixels",
        "oversized",
    ],
)
def test_thumbnail_must_be_a_decodable_bounded_png(tmp_path, invalid):
    path = _folder(tmp_path, "project")
    home.remember(path)
    good = _url(_png())
    home.thumbnail(path, good)
    with pytest.raises(ValueError):
        home.thumbnail(path, invalid)
    assert home.recent()[0]["thumbnail"] == good


def test_reject_arbitrary_paths_and_unknown_ids(tmp_path):
    path = _folder(tmp_path, "project")
    key = home.remember(path)
    with pytest.raises(ValueError):
        home.pin(key, 1)
    for invalid in ("", None, path.as_posix(), "../recent.json", "x:0000"):
        with pytest.raises(ValueError):
            home.resolve_recent(invalid)
        with pytest.raises(ValueError):
            home.forget(invalid)
        with pytest.raises(ValueError):
            home.pin(invalid, False)
    with pytest.raises(FileNotFoundError):
        home.resolve_recent("0" * 32)
    assert home.resolve_recent(key) == path
    file = path / "part.stl"
    file.write_text("file")
    for excluded in (file, Path("."), Path.home(), Path(path.anchor)):
        with pytest.raises(ValueError):
            home.remember(excluded)


def test_concurrent_updates_keep_independent_projects_and_preferences(tmp_path):
    folders = [_folder(tmp_path, f"part{i}") for i in range(12)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(home.remember, folders))
        list(pool.map(home.pin, ids, [True] * len(ids)))
        list(pool.map(home.preferences, [{"theme": "dark"}, {"shortcuts": False}]))
    assert home.prefs() == {"theme": "dark", "shortcuts": False}
    assert {r["id"] for r in home.recent() if r["pinned"]} == set(ids)

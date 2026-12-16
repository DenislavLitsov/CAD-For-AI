"""Verify the public documentation and offline web assets of a CAD_For_AI wheel or sdist, without extraction."""

from __future__ import annotations

import argparse
import json
import re
import stat
import tarfile
import zipfile
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

from build_site import CATALOG, ROOT, check_text, navigation, op_paths, page_paths, read_public, topic_map

TOPICS = "reference/topics.json"
MAX_PAGE = 8 * 1024**2
MAX_INITIAL_JS = 1_500_000
MAX_VIEWER_FONTS = 400_000
VIEWER_SCHEMAS = ("viewer-api-1.json", "viewer-index-1.json", "viewer-overlay-1.json")


def font_assets(css: str) -> set[str]:
    """Only local, flat WOFF2 assets are part of the installed viewer."""
    fonts = set()
    for raw in re.findall(r"url\(([^)]+)\)", css):
        source = raw.strip().strip("\"'")
        if ".woff" in source:
            if not re.fullmatch(r"/assets/[\w.-]+\.woff2", source):
                raise ValueError("Invalid local font path")
            fonts.add(source[1:])
    return fonts


def member_name(path: str, *, sdist: bool) -> str:
    pieces = PurePosixPath(path).parts
    if not pieces or ".." in pieces or "\\" in path or ":" in path or path.startswith("/"):
        raise ValueError("Invalid archive member path")
    if sdist:
        if len(pieces) < 2:
            raise ValueError("Unscoped source archive member")
        pieces = pieces[1:]
    if {s.casefold() for s in pieces} & {
        ".git",
        ".cadforai",
        ".env",
        ".venv",
        "node_modules",
        "__pycache__",
        "impl_notes",
    }:
        raise ValueError("Local-only file in distribution")
    name = "/".join(pieces)
    if "docs/design/" in name.casefold() or name.casefold().endswith((".key", ".pem", ".pfx", ".pyc")):
        raise ValueError("Private file in distribution")
    return name


def required(path: str) -> bool:
    return path.startswith(
        (
            "docs/",
            "cad_for_ai/data/docs/",
            "cad_for_ai/viewer/static/",
            "src/cad_for_ai/viewer/static/",
            "viewer/schemas/",
            "cad_for_ai/data/viewer/",
        )
    )


def members(path: Path) -> Iterator[tuple[str, bytes]]:
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as wheel:
            for info in wheel.infolist():
                if info.is_dir():
                    continue
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise ValueError("Linked wheel member")
                name = member_name(info.filename, sdist=False)
                if required(name):
                    if info.file_size > MAX_PAGE:
                        raise ValueError("Oversized documentation or viewer asset")
                    yield name, wheel.read(info)
        return
    if not path.name.endswith(".tar.gz"):
        raise ValueError("Expected a .whl or .tar.gz archive")
    with tarfile.open(path, "r:gz") as archive:
        for item in archive:
            if item.isdir():
                continue
            if not item.isfile():
                raise ValueError("Non-file in source distribution")
            name = member_name(item.name, sdist=True)
            if required(name):
                if item.size > MAX_PAGE:
                    raise ValueError("Oversized documentation or viewer asset")
                stream = archive.extractfile(item)
                if stream is None:
                    raise ValueError("Unreadable source distribution member")
                with stream:
                    yield name, stream.read()


def verify(path: Path) -> dict:
    wheel = path.suffix == ".whl"
    docs = "cad_for_ai/data/docs/" if wheel else "docs/"
    static = ("cad_for_ai/" if wheel else "src/cad_for_ai/") + "viewer/static/"
    schemas = "cad_for_ai/data/viewer/" if wheel else "viewer/schemas/"
    catalog = json.loads(read_public(ROOT, "docs/" + CATALOG))
    public = [*page_paths(navigation()), *op_paths(catalog)]
    expected = {docs + name for name in [*public, CATALOG, TOPICS]}
    entries = {}
    for name, content in members(path):
        if name in entries:
            raise ValueError("Duplicate archive entry")
        entries[name] = content
    if {key for key in entries if not key.startswith(static)} != expected | {schemas + s for s in VIEWER_SCHEMAS}:
        raise ValueError("Archive documentation differs from the public inventory")
    for filename in VIEWER_SCHEMAS:
        body = entries[schemas + filename].decode("utf8").replace("\r\n", "\n")
        if body != (ROOT / "viewer/schemas" / filename).read_text("utf8"):
            raise ValueError("Stale viewer schema in archive")
    for name in expected:
        body = entries[name].decode("utf8").replace("\r\n", "\n")
        check_text(name, body)
        if body != read_public(ROOT, "docs/" + name[len(docs) :]):
            raise ValueError("Stale public documentation in archive")
    if json.loads(entries[docs + TOPICS]) != topic_map(public):
        raise ValueError("Topic map does not match the documentation")
    html = entries.get(static + "index.html", b"").decode("utf8")
    assets = set(re.findall(r'(?:src|href)="/(assets/[\w.-]+)"', html))
    if not any(a.endswith(".js") for a in assets) or not any(a.endswith(".css") for a in assets):
        raise ValueError("Build the viewer before creating a distribution")
    # Include every entry script and module preload. A picking worker discovered
    # below is still required, but its code is only requested for pickable data.
    initial_js = sum(len(entries.get(static + a, b"")) for a in assets if a.endswith(".js"))
    if initial_js > MAX_INITIAL_JS:
        raise ValueError(f"Initial viewer JavaScript exceeds {MAX_INITIAL_JS} bytes ({initial_js})")
    # Vite references separate module workers from the main JavaScript, not index.html.
    for asset in tuple(assets):
        if asset.endswith(".css"):
            assets.update(font_assets(entries.get(static + asset, b"").decode("utf8")))
        if asset.endswith(".js"):
            script = entries.get(static + asset, b"").decode("utf8")
            assets.update(re.findall(r"""["'`]/(assets/[\w.-]+\.worker-[\w-]+\.js)["'`]""", script))
    bundled = {key for key in entries if key.startswith(static)}
    if bundled != {static + "index.html", *(static + a for a in assets)} or not all(
        entries[static + a] for a in assets
    ):
        raise ValueError("Viewer asset list does not match its entry point")
    fonts = [entries[static + key] for key in assets if key.endswith(".woff2")]
    font_bytes = sum(map(len, fonts))
    if any(not body.startswith(b"wOF2") for body in fonts) or font_bytes > MAX_VIEWER_FONTS:
        raise ValueError("Invalid or oversized viewer fonts")
    return {
        "archive": path.name,
        "pages": len(public),
        "assets": len(assets) + 1,
        "initial_js_bytes": initial_js,
        "font_bytes": font_bytes,
        "ok": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", type=Path, nargs="+")
    args = parser.parse_args()
    for path in args.archives:
        try:
            print(json.dumps(verify(path)))
        except (ValueError, OSError, tarfile.TarError, zipfile.BadZipFile) as exc:
            print(json.dumps({"ok": False, "error": str(exc) if isinstance(exc, ValueError) else type(exc).__name__}))
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Exercise package privacy and completeness checks without installing a package."""

import io
import json
import runpy
import tarfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def checker(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    return runpy.run_path(str(ROOT / "tools/check_distribution.py"))


@pytest.mark.parametrize(
    "name", ["docs/design/note", "a/.cadforai/doc", "src/key.pem", "a/../b", "/tmp/file", "a\\doc"]
)
def test_private_and_invalid_members(checker, name):
    with pytest.raises(ValueError) as error:
        checker["member_name"](name, sdist=False)
    assert name not in str(error.value)


@pytest.mark.parametrize("wheel", [True, False])
def test_documentation_and_static_inventory(tmp_path, checker, wheel):
    destination = tmp_path / ("package.whl" if wheel else "package.tar.gz")
    docs = "cad_for_ai/data/docs/" if wheel else "docs/"
    static = ("cad_for_ai/" if wheel else "src/cad_for_ai/") + "viewer/static/"
    topics = json.loads((ROOT / "docs/reference/topics.json").read_text("utf8"))
    pages = {
        docs + name: (ROOT / "docs" / name).read_bytes()
        for name in (*topics.values(), "reference/catalog.json", "reference/topics.json")
    }
    schemas = "cad_for_ai/data/viewer/" if wheel else "viewer/schemas/"
    for filename in checker["VIEWER_SCHEMAS"]:
        pages[schemas + filename] = (ROOT / "viewer/schemas" / filename).read_bytes()
    pages[static + "index.html"] = b'<link href="/assets/style.css"><script src="/assets/app.js"></script>'
    pages[static + "assets/style.css"] = b"html{}"
    pages[static + "assets/app.js"] = b"new Worker(new URL(`/assets/picking.worker-test.js`,import.meta.url))"
    worker = static + "assets/picking.worker-test.js"
    pages[worker] = b"self.onmessage = () => {}"

    def write():
        if wheel:
            with zipfile.ZipFile(destination, "w") as archive:
                for key, value in pages.items():
                    archive.writestr(key, value)
        else:
            with tarfile.open(destination, "w:gz") as archive:
                for key, value in pages.items():
                    entry = tarfile.TarInfo("package/" + key)
                    entry.size = len(value)
                    archive.addfile(entry, io.BytesIO(value))

    write()
    verified = checker["verify"](destination)
    assert verified["pages"] == len(topics) and verified["assets"] == 4
    assert verified["initial_js_bytes"] == len(pages[static + "assets/app.js"])
    assert verified["font_bytes"] == 0
    html = pages[static + "index.html"]
    pages[static + "index.html"] += b'<link rel="modulepreload" href="/assets/chunk.js">'
    chunk = static + "assets/chunk.js"
    pages[chunk] = b" " * (1_500_000 - verified["initial_js_bytes"])
    write()
    assert checker["verify"](destination)["initial_js_bytes"] == 1_500_000
    pages[chunk] += b" "
    write()
    with pytest.raises(ValueError, match="Initial viewer JavaScript"):
        checker["verify"](destination)
    pages[static + "index.html"] = html
    del pages[chunk]
    pages[static + "assets/style.css"] = b"@font-face{src:url(/assets/font-normal.woff2)}"
    write()
    with pytest.raises(ValueError, match="asset list"):
        checker["verify"](destination)
    pages[static + "assets/font-normal.woff2"] = b"wOF2sample"
    write()
    with_font = checker["verify"](destination)
    assert with_font["assets"] == 5 and with_font["font_bytes"] == 10
    pages[static + "assets/font-normal.woff2"] = b"wOF2" + b"x" * 399997
    write()
    with pytest.raises(ValueError, match="oversized viewer fonts"):
        checker["verify"](destination)
    pages[static + "assets/font-normal.woff2"] = b"wOF2sample"
    schema = schemas + "viewer-api-1.json"
    saved = pages[schema]
    pages[schema] = b"{}"
    write()
    with pytest.raises(ValueError, match="Stale viewer schema"):
        checker["verify"](destination)
    pages[schema] = saved
    content = pages.pop(worker)
    write()
    with pytest.raises(ValueError, match="asset list"):
        checker["verify"](destination)
    pages[worker] = content
    pages[docs + "unlisted.md"] = b"Do not publish this."
    write()
    with pytest.raises(ValueError, match="public inventory"):
        checker["verify"](destination)
    del pages[docs + "unlisted.md"]
    del pages[static + "assets/app.js"]
    write()
    with pytest.raises(ValueError, match="asset list"):
        checker["verify"](destination)

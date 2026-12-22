"""Verify the public documentation builder, including isolated negative privacy tests."""

from __future__ import annotations

import hashlib
import html
import json
import runpy
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools/build_site.py"
site = runpy.run_path(str(SCRIPT))


def test_stage_includes_only_approved_files(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    records = {
        "index.md": "# Hello",
        "ops/demo.measure.md": "# demo.measure",
        "reference/catalog.json": json.dumps({"implemented": [{"name": "demo.measure"}], "reserved": []}),
        "unlisted.md": "private",
        "domains/notes.md": "private",
        "ops/demo.other.md": "private",
        "design/secret.md": "private",
        "design/subfolder/notes.json": "private",
    }
    for name, body in records.items():
        path = docs / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    source = tmp_path / "stage"
    names = site["stage"](tmp_path, source, ["index.md"])
    assert names == ["index.md", "ops/demo.measure.md"]
    assert {p.relative_to(source).as_posix() for p in source.rglob("*") if p.is_file()} == {
        "index.md",
        "ops/demo.measure.md",
        "reference/catalog.json",
        "reference/topics.json",
    }
    # Even a listed file cannot alias another source.
    (docs / "ops/demo.measure.md").unlink()
    (docs / "ops/demo.measure.md").hardlink_to(docs / "unlisted.md")
    with pytest.raises(ValueError, match="linked public source"):
        site["stage"](tmp_path, tmp_path / "second", ["index.md"])


@pytest.mark.parametrize(
    "unsafe",
    [
        "docs/design/unrelated.md",
        "docs%2Fdesign%2Funrelated.md",
        r"docs\design\unrelated.md",
        "file:///local/data",
        r"D:\Users\someone\project",
        "C:/Users/someone/Documents",
        "/Users/someone/Desktop",
        "/home/someone/repository",
        "/tmp/input.json",
    ],
)
def test_private_references_are_rejected(unsafe: str) -> None:
    with pytest.raises(ValueError, match="local path or internal reference") as error:
        site["check_text"]("public.md", f"See [more]({unsafe})")
    assert unsafe not in str(error.value)


@pytest.mark.parametrize("name", ["../private", "demo/part", "a..b", "demo.a.md/abc", r"demo.\foo", ""])
def test_catalog_paths_are_not_arbitrary(name: str) -> None:
    with pytest.raises(ValueError, match="operation name"):
        site["op_paths"]({"implemented": [], "reserved": [{"name": name}]})


def test_failed_search_verification_does_not_expose_input(tmp_path: Path) -> None:
    search = tmp_path / "search"
    search.mkdir()
    index = search / "search_index.json"
    index.write_text('{"docs":[{"location":"index.html"},{"location":"unknown.html"}]}', encoding="utf-8")
    with pytest.raises(ValueError, match="unexpected"):
        site["verify"](tmp_path, ["index.md"])
    index.write_text('{"docs":[{"location":"index.html","text":"/home/example/notes"}]}', encoding="utf-8")
    with pytest.raises(ValueError, match="internal reference"):
        site["verify"](tmp_path, ["index.md"])


@pytest.fixture
def manual_pages(tmp_path: Path):
    for path in (
        "assets/stylesheets/main.test.css",
        "assets/javascripts/bundle.test.js",
        "assets/javascripts/workers/search.test.js",
        "index.html",
        "ops/demo.html",
        "ops/demo.md",
        "llms.txt",
        "unlisted.html",
    ):
        dest = tmp_path / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("", encoding="utf-8")
    (tmp_path / "index.html").write_text(
        '<h1 id="start">CAD</h1><a href="ops/demo.html#units-mm%C2%B3">Open</a>', encoding="utf-8"
    )
    (tmp_path / "ops/demo.html").write_text(
        '<a href="../index.html#start">Home</a><h2 id="units-mm³">Volume</h2>'
        '<a href="demo.md" download>Markdown</a><a href="#units-mm³">Section</a>'
        '<link rel="stylesheet" href="../assets/stylesheets/main.test.css">'
        '<a href="https://example.com/doc">Reference</a>'
        '<template>&lt;a href="missing.html"&gt;Quoted example&lt;/a&gt;</template>',
        encoding="utf-8",
    )
    return tmp_path.resolve(), ["index.md", "ops/demo.md"]


def test_offline_navigation_resolves_sections_search_and_downloads(manual_pages):
    (manual_pages[0] / "llms.txt").write_text("[Volume](ops/demo.md#units-mm%C2%B3)", encoding="utf-8")
    site["verify_navigation"](*manual_pages, [{"location": "index.html"}, {"location": "ops/demo.html#units-mm³"}])


@pytest.mark.parametrize(
    "element",
    [
        '<a href="..">Home</a>',
        '<a href=".">Folder</a>',
        '<a href="../index.html/">Directory</a>',
        '<a href="../index.html/%2e">Encoded directory</a>',
        '<a href="https://[private-marker">Malformed URL</a>',
        '<a href="../unlisted.html">Present in the build but omitted from the ZIP</a>',
        '<a href="../index.html#unknown">Missing section</a>',
        '<a href="private-marker.html">Broken</a>',
        '<img src="../assets/cad.svg">',
        '<script src="https://example.com/private-marker.js"></script>',
    ],
)
def test_unusable_offline_link_fails_without_echoing_its_target(manual_pages, element):
    page = manual_pages[0] / "ops/demo.html"
    page.write_text(page.read_text(encoding="utf-8") + element, encoding="utf-8")
    with pytest.raises(ValueError, match="ops/demo.html") as error:
        site["verify_navigation"](*manual_pages, [])
    assert "private-marker" not in str(error.value)


def test_search_cannot_point_to_an_outdated_section(manual_pages):
    with pytest.raises(ValueError, match="search fragment"):
        site["verify_navigation"](*manual_pages, [{"location": "ops/demo.html#removed"}])


def test_offline_agent_index_checks_markdown_fragments(manual_pages):
    (manual_pages[0] / "llms.txt").write_text("[Broken](ops/demo.md#removed)", encoding="utf-8")
    with pytest.raises(ValueError, match="fragment in llms.txt"):
        site["verify_navigation"](*manual_pages, [])


def test_portable_agent_references_are_local_without_rewriting_source_or_examples(tmp_path: Path):
    raw = site["RAW"]
    original = f"# Index\n\n[Mass]({raw}/docs/ops/demo.md#mass)\n[Skill]({raw}/skills/demo.md)\n"
    heading = f"Source document [ops/demo.md]({raw}/docs/ops/demo.md)"
    example = f"```text\n[Quoted]({raw}/docs/ops/demo.md)\n```"
    full = f"# Full\n\n{heading}\n\n{example}\n"
    (tmp_path / "llms.txt").write_text(original, encoding="utf-8")
    (tmp_path / "llms-full.txt").write_text(full, encoding="utf-8")
    output = tmp_path / "public"
    output.mkdir()
    site["write_agent_files"](tmp_path, output, ["ops/demo.md"])
    short = (output / "llms.txt").read_text(encoding="utf-8")
    assert "[Mass](ops/demo.md#mass)" in short and f"[Skill]({raw}/skills/demo.md)" in short
    portable = (output / "llms-full.txt").read_text(encoding="utf-8")
    assert "Source document [ops/demo.md](ops/demo.md)" in portable and example in portable
    assert (tmp_path / "llms.txt").read_text(encoding="utf-8") == original
    assert (tmp_path / "llms-full.txt").read_text(encoding="utf-8") == full
    with pytest.raises(ValueError, match="Unpackaged document"):
        site["write_agent_files"](tmp_path, output, ["other.md"])
    with pytest.raises(ValueError, match="does not cover"):
        site["write_agent_files"](tmp_path, output, ["ops/demo.md", "other.md"])
    (tmp_path / "llms-full.txt").write_text(full + heading, encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid source heading"):
        site["write_agent_files"](tmp_path, output, ["ops/demo.md"])


def test_page_copy_only_includes_inert_public_text():
    original = '# Test\n\n</template><script>alert("unknown");</script>\n\nr:<id> &amp; a < b.\n'
    controls = site["page_tools"]("ops/test.md", "test", original)
    assert "<script>" not in controls and controls.count("</template>") == 1
    content = controls.split("<template data-cad-source>", 1)[1].split("</template>", 1)[0]
    assert html.unescape(content) == original
    assert 'href="test.md" download' in controls
    site["check_text"]("test.html", controls)
    with pytest.raises(ValueError, match="internal reference"):
        site["check_text"]("test.html", site["page_tools"]("index.md", "overview", "docs/design/test"))


def test_offline_assets_use_exactly_one_local_worker_and_match_the_public_index(tmp_path: Path):
    search = tmp_path / "search"
    search.mkdir()
    index = search / "search_index.json"
    fields = {"title": {"boost": 1000}, "tags": {"boost": 1000000}}
    doc = {"config": {"lang": ["en"], "fields": fields}, "docs": [{"location": "index.html", "title": "mm³"}]}
    (tmp_path / "reference").mkdir()
    (tmp_path / "reference/catalog.json").write_text('{"implemented":[],"reserved":[]}', encoding="utf-8")
    index.write_text(json.dumps(doc), encoding="utf-8")
    workers = tmp_path / "assets/javascripts/workers"
    workers.mkdir(parents=True)
    with pytest.raises(ValueError, match="worker"):
        site["local_assets"](tmp_path)
    worker = "self.postMessage('hello')"
    (workers / "search.A.js").write_text(worker, encoding="utf-8")
    site["local_assets"](tmp_path)
    patched = (workers / "search.A.js").read_text(encoding="utf-8")
    assert patched.startswith(worker)
    assert patched.endswith((ROOT / "tools/manual/token-set.js").read_text(encoding="utf-8"))
    assert json.dumps(patched) in (search / "offline.js").read_text(encoding="utf-8")
    site["local_assets"](tmp_path)
    assert (workers / "search.A.js").read_text(encoding="utf-8") == patched
    site["verify"](tmp_path, ["index.md"])
    (search / "search_index.js").write_text("var __index={}", encoding="utf-8")
    with pytest.raises(ValueError, match="does not match"):
        site["verify"](tmp_path, ["index.md"])
    (workers / "search.B.js").write_text("unknown", encoding="utf-8")
    with pytest.raises(ValueError, match="worker"):
        site["local_assets"](tmp_path)


def test_operation_search_emphasizes_names_without_promoting_missing_providers():
    index = {
        "config": {"fields": {"title": {"boost": 1000}, "tags": {"boost": 1000000}}},
        "docs": [
            {"location": "ops/std.gear.html", "tags": ["existing"]},
            {"location": "ops/std.gear_bevel.html"},
            {"location": "ops/std.gear.html#verification"},
            {"location": "recipes/inspect_step.html"},
        ],
    }
    catalog = {"implemented": [{"name": "std.gear"}], "reserved": [{"name": "std.gear_bevel"}]}
    for _ in range(2):
        site["rank_search"](index, catalog)
    available, reserved, section, recipe = index["docs"]
    assert available["boost"] > reserved["boost"] > 1
    assert available["tags"] == ["existing", "spur gears", "printed gears"]
    assert "boost" not in recipe and "boost" not in section and "tags" not in reserved
    assert index["config"]["fields"]["tags"]["boost"] < 1000


def test_search_distinguishes_short_names_from_longer_variants():
    names = ["check.cnc5", "mesh.boolean_exact", "check.cnc", "mesh.boolean", "measure.mass"]
    catalog = {"implemented": [{"name": name} for name in names], "reserved": []}
    docs = {name: {"location": f"ops/{name}.html"} for name in names}
    index = {"config": {"fields": {"title": {"boost": 1000}, "tags": {}}}, "docs": list(docs.values())}
    site["rank_search"](index, catalog)
    for short, long in (("check.cnc", "check.cnc5"), ("mesh.boolean", "mesh.boolean_exact")):
        assert docs[short]["boost"] > docs[long]["boost"] == docs["measure.mass"]["boost"]
    assert "3 axis milling" in docs["check.cnc"]["tags"]
    assert "5 axis milling" in docs["check.cnc5"]["tags"]


def test_archive_refuses_an_existing_file_or_non_zip_destination(tmp_path):
    seen = tmp_path / "existing.zip"
    seen.write_bytes(b"keep")
    for path in (seen, tmp_path / "manual.html"):
        with pytest.raises(ValueError, match="new .zip"):
            site["archive_manual"](tmp_path, ["index.md"], path)
    assert seen.read_bytes() == b"keep"


def test_archive_inventory_does_not_glob_unreviewed_content(tmp_path):
    for name in (
        "assets/stylesheets/main.test.css",
        "assets/javascripts/bundle.test.js",
        "assets/javascripts/workers/search.test.js",
        "assets/javascripts/workers/search.test.js.map",
        "private.md",
        "tokens.txt",
        "ops/unlisted.html",
        "design/secret.txt",
    ):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test", encoding="utf-8")
    names = site["archive_files"](tmp_path, ["index.md", "ops/demo.measure.md"])
    assert "ops/demo.measure.html" in names and "assets/stylesheets/main.test.css" in names
    assert not any(key in entry for key in ("unlisted", "design/", "tokens", "private", ".map") for entry in names)


def test_recipe_metadata_follows_the_registered_operation(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    check = runpy.run_path(str(ROOT / "tools/gen_docs.py"))["check_recipe"]
    entries = {"asm.sweep": SimpleNamespace(stability="stable")}
    current = "---\nop: asm.sweep\nstability: stable\n---\n# Motion"
    check("motion.md", current, entries)
    for bad in (current.replace("stable", "beta"), current.replace("asm.sweep", "asm.missing"), "# Motion"):
        with pytest.raises(ValueError, match="motion.md"):
            check("motion.md", bad, entries)


def test_docs_examples_execute(ws) -> None:
    """Run the actual snippets so updated examples cannot silently disagree with the guides."""
    from cad_for_ai import call

    guide = (ROOT / "docs/concepts/pipelines-and-intents.md").read_text(encoding="utf-8")
    pipeline = json.loads(guide.split("```json\n")[1].split("```")[0])
    for height, verdict, mass in [(30, "pass", 16.2), (32, "fail", 17.28)]:
        result = call("design.run", pipeline=pipeline, vars={"height_mm": height}).unwrap()
        assert result.verdict == verdict
        assert result.data["outputs"]["mass_g"] == pytest.approx(mass)
    script = ws.root / "example.py"
    script.write_text(guide.split("```python\n")[1].split("```")[0], encoding="utf-8")
    process = subprocess.run(
        [sys.executable, str(script)], cwd=ws.root, capture_output=True, encoding="utf-8", timeout=120, check=False
    )
    assert process.returncode == 0, process.stderr
    assert "pass" in process.stdout and "dimension_1" in process.stdout


@pytest.mark.integration
def test_build_public_html_and_markdown(tmp_path: Path) -> None:
    pytest.importorskip("mkdocs")
    pytest.importorskip("material")
    output = tmp_path / "public"
    command = [sys.executable, str(SCRIPT), "--output", str(output)]
    run = subprocess.run(command, cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=240, check=False)
    assert run.returncode == 0, (run.stdout, run.stderr)
    assert "Verified" in run.stdout
    index = (output / "index.html").read_text(encoding="utf-8")
    assert 'rel="alternate" type="text/markdown" href="index.md"' in index
    assert "SoftwareSourceCode" in index
    assert "concepts/units-and-accuracy.html" in index
    assert "reference/catalog.json" in index
    assert 'data-topic="overview"' in index
    assert 'src="search/offline.js"' in index
    assert 'src="assets/cad-page.js"' in index
    assert 'href="assets/cad-manual.css"' in index
    assert "Copy for AI" in index and "Copy docs command" in index
    assert all((output / name).is_file() for name in ("llms.txt", "llms-full.txt", "reference/catalog.json"))
    agent_index = (output / "llms.txt").read_text(encoding="utf-8")
    assert "[Agent guide](agent-guide.md)" in agent_index
    assert "[Operation catalog](reference/catalog.json)" in agent_index
    assert f"{site['RAW']}/docs/" not in agent_index
    full = (output / "llms-full.txt").read_text(encoding="utf-8")
    assert "Source document [ops/gcode.fill.md](ops/gcode.fill.md)" in full
    assert not (output / "design").exists()
    search = json.loads((output / "search/search_index.json").read_text(encoding="utf-8"))
    offline = (output / "search/search_index.js").read_text(encoding="utf-8")
    assert json.loads(offline.removeprefix("var __index=").removesuffix(";\n")) == search
    topics = json.loads((output / "reference/topics.json").read_text(encoding="utf-8"))
    for topic, markdown in topics.items():
        file = output / markdown
        article = file.with_suffix(".html").read_text(encoding="utf-8")
        root = "../" * (len(Path(markdown).parts) - 1)
        assert f'src="{root}search/offline.js"' in article
        assert f'data-topic="{topic}"' in article
        assert f'href="{file.name}" download' in article
        text = article.split("<template data-cad-source>", 1)[1].split("</template>", 1)[0]
        assert html.unescape(text) == file.read_text(encoding="utf-8")
    indexed = {doc["location"].split("#", 1)[0] for doc in search["docs"]}
    for page in (
        "agent-guide",
        "viewer",
        "connect",
        "benchmark",
        "domains/workspace-events",
        "domains/viewer-bridge",
        "domains/viewer-follow",
        "ops/measure.mass",
        "plugins/wanted",
        "recipes/design_search",
        "reference/pitfalls",
    ):
        assert f"{page}.html" in indexed
        assert (output / f"{page}.md").is_file()
    recipe = (output / "recipes/design_search.md").read_text(encoding="utf-8")
    assert f"{site['REPO']}/blob/main/examples/design_search/example.py" in recipe
    # A previous build or a user-owned file cannot be silently removed or mixed into this build.
    other = output / "unrelated.txt"
    other.write_text("unchanged", encoding="utf-8")
    bundle = tmp_path / "portable" / "manual.zip"
    digest = site["archive_manual"](output, list(topics.values()), bundle)
    assert hashlib.sha256(bundle.read_bytes()).hexdigest() == digest
    with zipfile.ZipFile(bundle) as zf:
        assert zf.testzip() is None
        assert other.name not in zf.namelist()
        for item in ("index.html", "llms.txt", "llms-full.txt", "ops/measure.mass.md", "search/search_index.js"):
            assert zf.read(item) == (output / item).read_bytes()
        for name in ("NOTICE", "LICENSE", "licenses/mkdocs-material.txt", "licenses/mkdocs.txt"):
            assert zf.read(name).strip()
    run = subprocess.run(command, cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=120, check=False)
    assert run.returncode != 0 and "empty output directory" in run.stderr
    assert other.read_text(encoding="utf-8") == "unchanged"

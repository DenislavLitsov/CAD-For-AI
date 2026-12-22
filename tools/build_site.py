"""Build the public CAD_For_AI documentation locally.

Use a separate source directory to prevent MkDocs or its search plugin from ever
seeing unrelated files. No directory walk, glob, or automatic Git file discovery
is used for inputs. The navigation below and the generated operation catalog are
the public page list for this build.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import logging
import posixpath
import re
import shutil
import sys
import tempfile
import zipfile
from html.parser import HTMLParser
from itertools import pairwise
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/DenislavLitsov/CAD-For-AI"
RAW = "https://raw.githubusercontent.com/DenislavLitsov/CAD-For-AI/main"
CATALOG = "reference/catalog.json"
AGENT_FILES = ("llms.txt", "llms-full.txt")
CONCEPTS = """
    results-and-verdicts model-references units-and-accuracy workspace-and-cache pipelines-and-intents
"""
DOMAINS = """
    agent-interfaces core workspace-events viewer-follow viewer-bridge io measurement-basics measurement-advanced
    sketch-and-drawings parts-and-sheet-metal meshes-and-sdf standard-parts-and-fits fits-and-cutting
    assemblies-and-calculators calculators manufacturing-checks manufacturing-costs print-in-place-and-generators slicing
    gcode-twin cnc-toolpaths building-models frame-pipe-board finite-elements pipelines-and-intent plugins
"""
RECIPES = {
    "Inspect geometry": "inspect_step scan_deviation sketch_from_image asset_gltf figurine_sdf",
    "Fit and motion": "std_parts bolt_fit stackup gearbox_motion pip_hinge",
    "Machining and forming": "bracket_cnc cnc_pocket laser_box sheet_bracket_dxf molding_review",
    "3D printing": "enclosure_print compare_slices solid_neck resin_prep",
    "Automation": "design_search regression_case plugin_belt",
}
EXTENSIONS = """
    writing-plugins composite-ops fixtures interfaces profile-kinds readers-writers rule-packs
    tool-adapters units-intents-kinds wanted
"""
SOFTWARE = {
    "@context": "https://schema.org",
    "@type": "SoftwareSourceCode",
    "name": "CAD_For_AI",
    "codeRepository": REPO,
    "programmingLanguage": "Python",
    "license": "https://www.apache.org/licenses/LICENSE-2.0",
    "description": "Local CAD modeling, measurements, engineering checks and MCP tools for agents.",
}

# Reject workstation paths and internal references before rendering and after
# search indexing. Normalize URL, JSON and Windows spellings for the same check.
RESTRICTED = re.compile(
    r"(?:\bdocs/design(?:/|\b)|\bimpl_notes\b|\bwork_packages\.json\b|\barchitecture\.md\b"
    r"|file:/+|(?<![a-z0-9])(?:[a-z]:/(?!/)|/(?:home|users|private/var|tmp)/))",
    re.IGNORECASE,
)
LINK = re.compile(r"\]\((\.\./[^)\s]+)\)")
OP = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+")


def check_text(name: str, text: str) -> None:
    normalized = unquote(html.unescape(text)).replace("\\", "/")
    if RESTRICTED.search(normalized) or ROOT.as_posix().casefold() in normalized.casefold():
        # A diagnostic must not reproduce potentially sensitive file contents.
        raise ValueError(f"{name} contains a local path or internal reference")


def read_public(root: Path, relative: str) -> str:
    """Reject traversal, symlinks, directory junctions and aliased inputs."""
    path = root / relative
    if not path.is_relative_to(root) or path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError(f"Missing or linked public source {relative}")
    text = path.read_text(encoding="utf-8")
    check_text(relative, text)
    return text


def pages(folder: str, names: str) -> list[str]:
    return [f"{folder}/{name}.md" for name in names.split()]


def navigation() -> list:
    return [
        {"Start here": [{"Overview": "index.md"}, "quickstart.md", "viewer.md", "connect.md", "agent-guide.md"]},
        {"Concepts": pages("concepts", CONCEPTS)},
        {"Guides": pages("domains", DOMAINS)},
        {"Recipes": [{label: pages("recipes", names)} for label, names in RECIPES.items()]},
        {"Reference": ["capabilities.md", "reference/pitfalls.md", "errors.md", "validation.md", "benchmark.md"]},
        {"Plugins": pages("plugins", EXTENSIONS)},
    ]


def page_paths(tree: list | dict | str):
    if isinstance(tree, str):
        yield tree
        return
    for node in tree.values() if isinstance(tree, dict) else tree:
        yield from page_paths(node)


def op_paths(catalog: dict) -> list[str]:
    names = [entry["name"] for key in ("implemented", "reserved") for entry in catalog[key]]
    if not names or len(set(names)) != len(names) or not all(OP.fullmatch(name) for name in names):
        raise ValueError("Invalid or duplicate operation name in catalog")
    return [f"ops/{name}.md" for name in names]


def topic_map(names: list[str]) -> dict[str, str]:
    """Public topic -> relative Markdown path. MCP reserves 'index' for the topic list."""
    topics = {"overview" if name == "index.md" else PurePosixPath(name).stem: name for name in names}
    if len(topics) != len(names) or "index" in topics:
        raise ValueError("Duplicate or reserved documentation topic")
    return topics


def external_links(name: str, text: str) -> str:
    """Keep local documentation links. Resolve repository artifacts on GitHub."""

    def fix(match: re.Match) -> str:
        relative = posixpath.normpath(posixpath.join("docs", posixpath.dirname(name), match[1]))
        if relative.startswith("docs/"):
            return match[0]
        if not relative.startswith(("bench/", "examples/", "tests/", "src/", "tools/")):
            raise ValueError(f"Unexpected repository link in {name}")
        return f"]({REPO}/blob/main/{relative})"

    return LINK.sub(fix, text)


def stage(root: Path, source: Path, nav: list) -> list[str]:
    root = root.resolve()
    catalog = read_public(root, f"docs/{CATALOG}")
    names = list(page_paths(nav)) + op_paths(json.loads(catalog))
    for name in names:
        text = external_links(name, read_public(root, f"docs/{name}"))
        dest = source / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8", newline="\n")
    (source / CATALOG).parent.mkdir(exist_ok=True)
    (source / CATALOG).write_text(catalog, encoding="utf-8", newline="\n")
    index = json.dumps(topic_map(names), sort_keys=True, indent=2)
    (source / "reference/topics.json").write_text(index + "\n", encoding="utf-8", newline="\n")
    return names


def write_agent_files(root: Path, site: Path, names: list[str]) -> None:
    """Keep the repository's online index intact. Point the portable copy at its own files."""
    prefix = re.escape(f"{RAW}/docs/")
    available = {*names, CATALOG, "reference/topics.json"}

    def local(match: re.Match) -> str:
        target = match[1]
        if target.partition("#")[0] not in available:
            raise ValueError("Unpackaged document in the agent index")
        return f"]({target})"

    index = read_public(root, "llms.txt")
    index = re.sub(r"\]\(" + prefix + r"([^)\s]+)\)", local, index)
    title, _, rest = index.partition("\n")
    index = (
        f"{title}\n\n"
        "Open the linked Markdown and JSON files relative to this folder. "
        "Use the [full agent manual](llms-full.txt) for offline indexing. "
        "The repository instructions and agent skill links require internet access.\n" + rest
    )
    (site / "llms.txt").write_text(index, encoding="utf-8", newline="\n")

    # Only rewrite source headings. A code sample or an external reference in a topic must
    # survive unchanged, even if it quotes a URL on the same host.
    seen: set[str] = set()

    def heading(match: re.Match) -> str:
        name = match[1]
        if name != match[2] or name not in available or name in seen:
            raise ValueError("Invalid source heading in the full agent manual")
        seen.add(name)
        return f"Source document [{name}]({name})"

    full = read_public(root, "llms-full.txt")
    full = re.sub(r"(?m)^Source document \[([^\]]+)\]\(" + prefix + r"([^)\s]+)\)$", heading, full)
    if seen != set(names):
        raise ValueError("The full agent manual does not cover the packaged topics")
    title, _, rest = full.partition("\n")
    full = (
        f"{title}\n\n"
        "Each Source document link points to a file in this folder. Resolve relative links "
        "inside a topic from its source file.\n" + rest
    )
    (site / "llms-full.txt").write_text(full, encoding="utf-8", newline="\n")


def page_tools(name: str, topic: str, text: str) -> str:
    """Keep the original Markdown out of the DOM's visible text and the search index."""
    data = html.escape(text, quote=False)
    filename = html.escape(PurePosixPath(name).name, quote=True)
    return f"""
<div class="cad-page-tools" data-topic="{html.escape(topic, quote=True)}">
  <div class="cad-actions" role="group" aria-label="Page actions">
    <button class="cad-action" type="button" data-cad-copy="page" hidden>
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
        <rect x="8" y="8" width="13" height="13" rx="2"/><path d="M5 16a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2"/>
      </svg>Copy for AI
    </button>
    <a class="cad-action" href="{filename}" download>
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
        <path d="M12 3v12m-5-5 5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>
      </svg>Download Markdown
    </a>
    <button class="cad-action" type="button" data-cad-copy="command" hidden>
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
        <path d="m3 5 7 7-7 7m10 0h8"/>
      </svg>Copy docs command
    </button>
  </div>
  <span role="status" aria-live="polite"></span>
  <textarea readonly rows="5" hidden></textarea>
  <template data-cad-source>{data}</template>
</div>"""


# Short task phrases help people who have not yet learned the operation names.
# Keep aliases out of the copyable page and retain the original search result titles.
SEARCH_TERMS = {
    "quickstart.html": [
        "install",
        "installation",
        "setup",
        "first steps",
        "how to install",
        "offline setup",
        "first install",
    ],
    "connect.html": ["MCP setup", "connect AI", "client settings", "test MCP"],
    "viewer.html": ["open model", "review part", "3D viewer", "rotate model"],
    "agent-guide.html": ["agent", "workflow", "MCP tools", "tool discovery"],
    "domains/assemblies-and-calculators.html": ["assemble", "parts", "make an assembly"],
    "domains/gcode-twin.html": ["check G-code", "check gcode", "inspect gcode", "missing layers"],
    "domains/slicing.html": ["slice", "PLA", "nozzle", "slicing", "OrcaSlicer", "PrusaSlicer"],
    "domains/io.html": ["STL", "STEP", "3MF", "open file", "convert model"],
    "ops/print.plate.html": ["print bed", "print a bed", "arrange parts", "print layout"],
    "ops/measure.thickness.html": ["thin walls", "wall thickness"],
    "ops/model.diff.html": ["compare revisions", "what changed"],
    "ops/asm.sweep.html": ["collision", "moving joint"],
    "ops/std.gear.html": ["spur gears", "printed gears"],
    "ops/io.read.html": ["STL", "STEP", "3MF", "open file", "import file"],
    "ops/gcode.fill.html": ["check gcode", "check G-code", "missing layers", "under extrusion", "check fill"],
    "ops/io.write.html": ["export STL", "export STEP", "export 3MF"],
    "ops/arch.scale_for_print.html": ["scale model", "thicken walls", "miniature building"],
    "ops/asm.solve.html": ["four bar", "closed linkage", "solve constraints"],
    "ops/check.cnc.html": ["3 axis milling", "three axis CNC", "3 axis CNC"],
    "ops/check.cnc5.html": ["5 axis milling", "five axis CNC", "tilted cutter"],
    "ops/cost.sheet.html": ["laser cutting cost", "sheet metal cost"],
    "ops/draw.pdf.html": ["technical drawing", "drawing PDF", "vector export"],
    "ops/ecad.board_outline.html": ["PCB outline", "circuit board", "KiCad"],
    "ops/fe.modal.html": ["natural frequencies", "vibration modes"],
    "ops/gen.hinge_box.html": ["hinged enclosure", "box with lid", "clamshell"],
    "ops/io.usd.html": ["OpenUSD", "USDZ", "USD stage"],
    "ops/print.pip_hinge.html": ["hinge pins", "print in place hinge"],
    "ops/print.split_for_bed.html": ["split model", "oversized print", "divide for printing"],
    "ops/print.support_blocker.html": ["support blocker", "prevent supports"],
    "ops/route.pipe.html": ["routing a tube", "pipe run", "bend radius"],
}


def rank_search(index: dict, catalog: dict) -> None:
    """Prefer operation titles for exact lookups while keeping guides in the results."""
    # Material also matches longer names with the same prefix. Keep check.cnc
    # ahead of check.cnc5 while leaving the longer name searchable on its own.
    names = sorted(item["name"] for item in catalog["implemented"])
    prefixes = {name for name, following in pairwise(names) if following.startswith(name)}
    titles = {f"ops/{name}.html": 4 if name in prefixes else 3 for name in names}
    titles.update({f"ops/{item['name']}.html": 2 for item in catalog["reserved"]})
    titles.update({"quickstart.html": 3, "connect.html": 2})
    # Material normally weights tags more than headings. Task synonyms are
    # secondary here, so a literal operation title should still win.
    fields = index["config"]["fields"]
    fields["tags"]["boost"] = fields["title"]["boost"] * 0.4
    for row in index["docs"]:
        location = row["location"]
        if location in titles:
            row["boost"] = titles[location]
        if location in SEARCH_TERMS:
            row["tags"] = list(dict.fromkeys([*row.get("tags", []), *SEARCH_TERMS[location]]))


def local_assets(site: Path) -> None:
    """Prepare Material's search index and English worker for a browser without a web server."""
    search = site / "search"
    index_path = search / "search_index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    workers = list((site / "assets/javascripts/workers").glob("search*.js"))
    if len(workers) != 1 or index.get("config", {}).get("lang") != ["en"]:
        raise ValueError("Check the offline worker and language assets for this theme")
    rank_search(index, json.loads((site / CATALOG).read_text(encoding="utf-8")))
    serialized = json.dumps(index, ensure_ascii=False, separators=(",", ":"))
    check_text("search/search_index.json", serialized)
    index_path.write_text(serialized, encoding="utf-8", newline="\n")
    # Apply the same numeric-token fix to the HTTP worker and its offline copy.
    worker = workers[0].read_text(encoding="utf-8")
    token_keys = read_public(ROOT, "tools/manual/token-set.js")
    if not worker.endswith(token_keys):
        worker += "\n" + token_keys
        workers[0].write_text(worker, encoding="utf-8", newline="\n")
    script = read_public(ROOT, "tools/manual/search.js")
    if script.count("__BUNDLED_WORKER__") != 1:
        raise ValueError("Missing or repeated offline worker placeholder")
    assets = {
        "search/offline.js": script.replace("__BUNDLED_WORKER__", json.dumps(worker)),
        "search/search_index.js": "var __index=" + json.dumps(index, separators=(",", ":")) + ";\n",
        "assets/cad-manual.css": read_public(ROOT, "tools/manual/manual.css"),
        "assets/cad-page.js": read_public(ROOT, "tools/manual/page.js"),
    }
    for path, content in assets.items():
        check_text(path, content)
        (site / path).write_text(content, encoding="utf-8", newline="\n")


def add_alternates(source: Path, site: Path, names: list[str]) -> None:
    topics = {path: topic for topic, path in topic_map(names).items()}
    for name in names:
        page = (site / name).with_suffix(".html")
        content = page.read_text(encoding="utf-8")
        if "</head>" not in content or "</h1>" not in content or '<script id="__config"' not in content:
            raise ValueError(f"Unexpected manual template for {name}")
        root = "../" * (len(PurePosixPath(name).parts) - 1)
        twin = PurePosixPath(name).name
        link = f'<link rel="alternate" type="text/markdown" href="{twin}">'
        link += f'\n<link rel="stylesheet" href="{root}assets/cad-manual.css">'
        link += f'\n<script src="{root}assets/cad-page.js" defer></script>'
        if name == "index.md":
            link += f'\n<script type="application/ld+json">{json.dumps(SOFTWARE)}</script>'
        content = content.replace("</head>", link + "\n</head>", 1)
        if name.startswith("ops/"):
            # GitHub requires escaped pipes even in code spans in tables. Python-Markdown
            # instead keeps that escape visible. Only normalize rendered operation cells.
            content = re.sub(r"<td><code>[^<]+</code></td>", lambda cell: cell[0].replace(r"\|", "|"), content)
        # Material reads __config when its main script runs, so load the local
        # worker URL after that JSON and before the theme's JavaScript.
        end = content.index("</script>", content.index('<script id="__config"')) + len("</script>")
        content = content[:end] + f'\n<script src="{root}search/offline.js"></script>' + content[end:]
        actions = page_tools(name, topics[name], (source / name).read_text(encoding="utf-8"))
        page.write_text(content.replace("</h1>", "</h1>" + actions, 1), encoding="utf-8", newline="\n")
        shutil.copyfile(source / name, site / name)
        # Material checks for a sitemap beside every alternate, including Markdown copies.
        sitemap = page.parent / "sitemap.xml"
        if not sitemap.exists():
            shutil.copyfile(site / "sitemap.xml", sitemap)


def verify(site: Path, names: list[str]) -> list[dict]:
    for path in site.rglob("*"):
        if path.suffix in {".html", ".md", ".json", ".txt", ".xml"}:
            check_text(path.relative_to(site).as_posix(), path.read_text(encoding="utf-8"))
    index = json.loads((site / "search/search_index.json").read_text(encoding="utf-8"))
    indexed = {item["location"].split("#", 1)[0] or "index.html" for item in index["docs"]}
    expected = {PurePosixPath(name).with_suffix(".html").as_posix() for name in names}
    if indexed != expected:
        raise ValueError(
            f"Search index differs from public pages ({len(expected - indexed)} missing, "
            f"{len(indexed - expected)} unexpected)"
        )
    offline_index = (site / "search/search_index.js").read_text(encoding="utf-8")
    if offline_index != "var __index=" + json.dumps(index, separators=(",", ":")) + ";\n":
        raise ValueError("Offline search does not match the public search index")
    return index["docs"]


def archive_files(site: Path, names: list[str]) -> list[str]:
    """Include the English manual, its machine-readable sources and only the runtime assets it uses."""
    public = {*names, *AGENT_FILES, CATALOG, "reference/topics.json", "404.html"}
    public.update(PurePosixPath(name).with_suffix(".html").as_posix() for name in names)
    public.update({"search/search_index.json", "search/search_index.js", "search/offline.js"})
    public.update({"assets/cad.svg", "assets/cad-page.js", "assets/cad-manual.css", "sitemap.xml"})
    public.update(str(PurePosixPath(name).with_name("sitemap.xml")) for name in names)
    for pattern in (
        "assets/stylesheets/*.css",
        "assets/javascripts/bundle*.js",
        "assets/javascripts/workers/search*.js",
    ):
        files = list(site.glob(pattern))
        if not files:
            raise ValueError(f"Missing theme assets matching {pattern}")
        public.update(path.relative_to(site).as_posix() for path in files)
    return sorted(public)


class PageLinks(HTMLParser):
    """Collect actual elements only. The copyable Markdown in each page is escaped text."""

    def __init__(self) -> None:
        super().__init__()
        self.anchors: set[str] = set()
        self.links: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for key, value in attrs:
            if not value:
                continue
            if key == "id" or (tag == "a" and key == "name"):
                self.anchors.add(value)
            if key in {"href", "src", "poster"} and tag in {"a", "link", "script", "img", "audio", "video", "source"}:
                self.links.append((tag, value))


def verify_navigation(site: Path, names: list[str], entries: list[dict]) -> None:
    """Validate local navigation against the ZIP inventory, independent of the web server."""
    inventory = {name for name in archive_files(site, names) if (site / name).is_file()}
    pages: dict[str, PageLinks] = {}
    for name in names:
        page = PurePosixPath(name).with_suffix(".html").as_posix()
        links = PageLinks()
        links.feed(read_public(site, page))
        links.close()
        pages[page] = links

    def check(origin: str, kind: str, href: str) -> None:
        # A browser can open a directory listing for "." even if HTTP serves the home page.
        # Resolve against the in-memory inventory. Never open a path supplied by a link.
        source = "search" if kind == "search" else f"<{kind}>"
        try:
            url = urlsplit(href)
        except ValueError:
            raise ValueError(f"Malformed {source} link in {origin}") from None
        if url.scheme or url.netloc:
            if kind == "a" and url.scheme in {"http", "https", "mailto"}:
                return
            raise ValueError(f"Non-local {source} resource in {origin}")
        path = unquote(url.path)
        target = posixpath.normpath(posixpath.join(posixpath.dirname(origin), path)) if path else origin
        directory = path and posixpath.basename(path) in {"", ".", ".."}
        if target not in inventory or directory or (kind == "search" and target not in pages):
            raise ValueError(f"Missing packaged {source} target in {origin}")
        # A Markdown target in the agent index refers to a section of the matching page.
        rendered = target.removesuffix(".md") + ".html" if target.endswith(".md") else target
        if url.fragment and rendered in pages and unquote(url.fragment) not in pages[rendered].anchors:
            raise ValueError(f"Missing {source} fragment in {origin}")

    for page, links in pages.items():
        for kind, href in links.links:
            check(page, kind, href)
    for href in re.findall(r"\]\(([^)\s]+)\)", read_public(site, "llms.txt")):
        check("llms.txt", "a", href)
    for entry in entries:
        # Search locations are relative to the manual's home page.
        check("index.html", "search", entry["location"])


def new_archive(target: Path) -> None:
    if target.suffix.lower() != ".zip" or target.exists() or target.is_symlink():
        raise ValueError("Choose a new .zip file for the manual")


def archive_manual(site: Path, names: list[str], target: Path) -> str:
    """Write a new ZIP only after checking every input and testing the compressed contents."""
    from importlib.metadata import distribution

    new_archive(target)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in archive_files(site, names):
            bundle.writestr(path, read_public(site, path))
        for path in ("LICENSE", "NOTICE"):
            bundle.writestr(path, read_public(ROOT, path))
        for name in ("mkdocs", "mkdocs-material"):
            package = distribution(name)
            license_text = package.read_text("licenses/LICENSE") or package.read_text("LICENSE")
            if not license_text:
                raise ValueError(f"Missing license for {name}")
            bundle.writestr(f"licenses/{name}.txt", license_text)
    with zipfile.ZipFile(data) as check:
        if check.testzip() is not None:
            raise ValueError("Offline manual ZIP failed verification")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("xb") as output:
            output.write(data.getbuffer())
    except FileExistsError:
        raise ValueError("Choose a new .zip file for the manual") from None
    return hashlib.sha256(data.getbuffer()).hexdigest()


def build(output: Path | None, archive: Path | None = None) -> int:
    from mkdocs.commands.build import build as render
    from mkdocs.config import load_config

    if output is not None and output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose an empty output directory to avoid overwriting or mixing files")
    if archive is not None:
        new_archive(archive)
    with tempfile.TemporaryDirectory(prefix="cadforai-docs-") as work:
        source, site = Path(work) / "public", Path(work) / "site"
        nav = navigation()
        names = stage(ROOT, source, nav)
        (source / "assets").mkdir()
        logo = read_public(ROOT, "viewer/desktop/build/icon.svg")
        (source / "assets/cad.svg").write_text(logo, encoding="utf-8", newline="\n")
        config = load_config(config_file=str(ROOT / "mkdocs.yml"), docs_dir=str(source), site_dir=str(site), nav=nav)
        render(config)
        local_assets(site)
        add_alternates(source, site, names)
        write_agent_files(ROOT, site, names)
        entries = verify(site, names)
        verify_navigation(site, names, entries)
        if archive is not None:
            digest = archive_manual(site.resolve(), names, archive)
            print(f"Manual ZIP SHA-256 {digest}")
        if output is not None:
            shutil.copytree(site, output, dirs_exist_ok=True)
        return len(names)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Validate a temporary build only")
    mode.add_argument("--archive", type=Path, help="Build and verify a new standalone .zip file")
    mode.add_argument("--output", type=Path, default=ROOT / "site", help="Empty destination directory")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    try:
        count = build(None if args.check or args.archive else args.output, args.archive)
    except ImportError as exc:
        print(f'Install the docs dependencies with uv pip install -e ".[docs]" ({exc.name})', file=sys.stderr)
        return 2
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Cannot build the manual ({type(exc).__name__}). Check permissions and free space.", file=sys.stderr)
        return 1
    print(f"Verified {count} HTML pages, Markdown copies, operation catalog and local search.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

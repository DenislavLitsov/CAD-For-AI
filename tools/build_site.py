"""Build the public CAD_For_AI documentation locally.

Use a separate source directory to prevent MkDocs or its search plugin from ever
seeing unrelated files. No directory walk, glob, or automatic Git file discovery
is used for inputs. The navigation below and the generated operation catalog are
the public page list for this build.
"""

from __future__ import annotations

import argparse
import html
import json
import logging
import posixpath
import re
import shutil
import sys
import tempfile
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/DenislavLitsov/CAD-For-AI"
CATALOG = "reference/catalog.json"
AGENT_FILES = ("llms.txt", "llms-full.txt")
CONCEPTS = """
    results-and-verdicts model-references units-and-accuracy workspace-and-cache pipelines-and-intents
"""
DOMAINS = """
    agent-interfaces core workspace-events viewer-follow viewer-bridge io measurement-basics measurement-advanced
    sketch-and-drawings parts-and-sheet-metal meshes-and-sdf standard-parts-and-fits fits-and-cutting
    assemblies-and-calculators calculators manufacturing-checks print-in-place-and-generators slicing
    gcode-twin finite-elements pipelines-and-intent plugins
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


def add_alternates(source: Path, site: Path, names: list[str]) -> None:
    for name in names:
        page = (site / name).with_suffix(".html")
        content = page.read_text(encoding="utf-8")
        if "</head>" not in content:
            raise ValueError(f"Missing page head for {name}")
        twin = PurePosixPath(name).name
        link = f'<link rel="alternate" type="text/markdown" href="{twin}">'
        if name == "index.md":
            link += f'\n<script type="application/ld+json">{json.dumps(SOFTWARE)}</script>'
        content = content.replace("</head>", link + "\n</head>", 1)
        if name.startswith("ops/"):
            # GitHub requires escaped pipes even in code spans in tables. Python-Markdown
            # instead keeps that escape visible. Only normalize rendered operation cells.
            content = re.sub(r"<td><code>[^<]+</code></td>", lambda cell: cell[0].replace(r"\|", "|"), content)
        download = f'<p><a href="{twin}" download>Download this page as Markdown</a></p>'
        page.write_text(content.replace("</article>", download + "\n</article>", 1), encoding="utf-8", newline="\n")
        shutil.copyfile(source / name, site / name)
        # Material checks for a sitemap beside every alternate, including Markdown copies.
        sitemap = page.parent / "sitemap.xml"
        if not sitemap.exists():
            shutil.copyfile(site / "sitemap.xml", sitemap)


def verify(site: Path, names: list[str]) -> None:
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


def build(output: Path | None) -> int:
    from mkdocs.commands.build import build as render
    from mkdocs.config import load_config

    if output is not None and output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose an empty output directory to avoid overwriting or mixing files")
    with tempfile.TemporaryDirectory(prefix="cadforai-docs-") as work:
        source, site = Path(work) / "public", Path(work) / "site"
        nav = navigation()
        names = stage(ROOT, source, nav)
        config = load_config(config_file=str(ROOT / "mkdocs.yml"), docs_dir=str(source), site_dir=str(site), nav=nav)
        render(config)
        add_alternates(source, site, names)
        for name in AGENT_FILES:
            (site / name).write_text(read_public(ROOT, name), encoding="utf-8", newline="\n")
        verify(site, names)
        if output is not None:
            shutil.copytree(site, output, dirs_exist_ok=True)
        return len(names)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Validate a temporary build only")
    mode.add_argument("--output", type=Path, default=ROOT / "site", help="Empty destination directory")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    try:
        count = build(None if args.check else args.output)
    except ImportError as exc:
        print(f'Install the docs dependencies with uv pip install -e ".[docs]" ({exc.name})', file=sys.stderr)
        return 2
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"Verified {count} HTML pages, Markdown copies, operation catalog and local search.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

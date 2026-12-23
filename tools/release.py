"""Small steps of the automatic release (.github/workflows/publish-pypi.yml). Only the standard library is needed.

python tools/release.py version 0.1.0a    the next free version of that series, for example 0.1.0a7
python tools/release.py readme            point the relative links of README.md to GitHub, for the page on PyPI
python tools/release.py notes 0.1.0a7     the release notes: .github/release-notes.md and the commits since the last tag
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import urllib.error
import urllib.request
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "cad-for-ai"
BLOB = "https://github.com/DenislavLitsov/CAD-For-AI/blob/main/"
RELATIVE_LINK = re.compile(r"\]\((?!https?://|mailto:|#)([^)\s]+)\)")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8").stdout


def published() -> set[str]:
    """Versions on PyPI. An unknown project has none; any other failure stops the release."""
    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/{PACKAGE}/json", timeout=30) as reply:
            return set(json.load(reply)["releases"])
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return set()
        raise


def next_version(series: str, taken: Iterable[str]) -> str:
    """The number after the highest one in use. PyPI never accepts the same version twice."""
    if not re.fullmatch(r"\d+\.\d+\.\d+(a|b|rc)", series):
        raise ValueError("Write the series like 0.1.0a, 0.1.0b or 0.1.0rc")
    numbers = [int(found[1]) for name in taken if (found := re.fullmatch(re.escape(series) + r"(\d+)", name))]
    return f"{series}{max(numbers, default=0) + 1}"


def absolute_links(text: str) -> str:
    return RELATIVE_LINK.sub(lambda found: f"]({BLOB}{found[1].removeprefix('./')})", text)


def changes() -> str:
    """Every commit since the last release, newest first, without its trailers."""
    tags = git("tag", "--list", "v*", "--merged", "HEAD", "--sort=-creatordate").split()
    if not tags:
        return "This is the first public version."
    parts = []
    for commit in git("log", "--format=%s%x1f%b%x1e", f"{tags[0]}..HEAD").split("\x1e"):
        subject, _, body = commit.strip().partition("\x1f")
        body = "\n".join(line for line in body.splitlines() if not re.match(r"[A-Z][\w-]+-[Bb]y: ", line)).strip()
        if subject:
            parts.append(f"### {subject}\n\n{body}".strip())
    return "\n\n".join(parts) or "No changes since the last version."


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("version").add_argument("series")
    commands.add_parser("readme")
    commands.add_parser("notes").add_argument("version")
    args = parser.parse_args()
    if args.command == "version":
        tags = {name.removeprefix("v") for name in git("tag", "--list", "v*").split()}
        print(next_version(args.series, published() | tags))
    elif args.command == "readme":
        page = ROOT / "README.md"
        page.write_text(absolute_links(page.read_text("utf-8")), "utf-8", newline="\n")
    else:
        template = (ROOT / ".github" / "release-notes.md").read_text("utf-8")
        print(template.replace("{version}", args.version).replace("{changes}", changes()).strip())


if __name__ == "__main__":
    main()

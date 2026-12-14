"""Read the same offline Markdown topics as the MCP docs resource."""

from __future__ import annotations

import argparse

NAME = "docs"
HELP = "read offline documentation by topic or list available topics"


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("topic", nargs="?", default="index", help="agent-guide, quickstart, operation name or another topic")


def run(args: argparse.Namespace) -> int:
    from cad_for_ai.core.stdio import protect_stdout
    from cad_for_ai.mcp.resources import read_doc

    text = read_doc(args.topic)
    stream = protect_stdout()
    stream.write(text.rstrip() + "\n")
    stream.flush()
    return 3 if text.startswith('{"ok":false') else 0

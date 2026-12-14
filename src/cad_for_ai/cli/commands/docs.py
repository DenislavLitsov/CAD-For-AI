"""Read the same offline Markdown topics as the MCP docs resource."""

from __future__ import annotations

import argparse

NAME = "docs"
HELP = "read offline documentation, list topics, or search for a task"


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("topic", nargs="?", help="topic, operation name, build or check (default index)")
    p.add_argument("--search", nargs="+", metavar="WORDS", help="find guides and operations by task words")
    p.add_argument("--limit", type=int, default=8, help="maximum number of search matches (default 8)")
    p.add_argument("--format", choices=("text", "json"), default="text", help="print Markdown or machine-readable JSON")


def run(args: argparse.Namespace) -> int:
    import subprocess
    import sys
    from pathlib import Path

    from cad_for_ai.cli.args import UsageError
    from cad_for_ai.cli.format import dumps_line
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.stdio import protect_stdout
    from cad_for_ai.mcp.resources import doc_topics, read_doc, search_docs

    stream = protect_stdout()
    if args.search:
        if args.topic:
            raise UsageError("choose either a topic or --search")
        if args.limit < 1:
            raise UsageError("--limit must be at least 1")
        results = search_docs(" ".join(args.search), limit=args.limit)
        if args.format == "json":
            text = dumps_line(results)
        else:
            text = "\n".join(f"{r['topic']} [{r['kind']}]  {r['title']}\n  {r['summary']}" for r in results)
            text = text or "No matches. Use cadforai docs for the list of topics."
        stream.write(text + "\n")
        stream.flush()
        return 0
    if args.topic in ("build", "check"):
        root = Path(__file__).resolve().parents[4]
        script = root / "tools/gen_docs.py"
        if (root / "src/cad_for_ai/cli/commands/docs.py").resolve() != Path(__file__).resolve() or not script.is_file():
            raise CadError(
                "E_DEP_MISSING",
                "documentation generation requires the source checkout",
                "use an editable installation of this repository",
            )
        flags = ["--check"] if args.topic == "check" else []
        return subprocess.run([sys.executable, str(script), *flags], cwd=root, stdout=stream, check=False).returncode
    topic = (args.topic or "index").strip().lower().removesuffix(".md")
    text = read_doc(topic)
    missing = text.startswith('{"ok":false')
    if not missing and args.format == "json":
        text = dumps_line(doc_topics() if topic == "index" else {"topic": topic, "markdown": text})
    stream.write(text.rstrip() + "\n")
    stream.flush()
    return 3 if missing else 0

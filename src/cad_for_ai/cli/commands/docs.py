"""Read the same offline Markdown topics as the MCP docs resource."""

from __future__ import annotations

import argparse

NAME = "docs"
HELP = "read offline documentation by topic or list available topics"


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("topic", nargs="?", default="index", help="topic, operation name, build or check")


def run(args: argparse.Namespace) -> int:
    import subprocess
    import sys
    from pathlib import Path

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.stdio import protect_stdout
    from cad_for_ai.mcp.resources import read_doc

    stream = protect_stdout()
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
    text = read_doc(args.topic)
    stream.write(text.rstrip() + "\n")
    stream.flush()
    return 3 if text.startswith('{"ok":false') else 0

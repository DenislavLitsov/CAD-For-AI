"""Start the local browser viewer for a workspace or one read-only CAD file."""

from __future__ import annotations

import argparse
from pathlib import Path

NAME = "view"
HELP = "inspect a local CAD project or model in an interactive browser viewer"


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("path", nargs="?", type=Path, help="project directory or STL, STEP or other supported file")
    p.add_argument("--port", type=int, default=0, help="loopback port, automatic by default")
    p.add_argument("--no-open", action="store_true", help="only print a link")
    p.add_argument("--json", action="store_true", help="emit one JSON startup record with a single-use viewer link")
    p.add_argument("--lifeline", action="store_true", help="exit when stdin closes")
    p.add_argument("--app", choices=["desktop", "browser"], default="browser")
    p.add_argument("--static", type=Path, help="local developer build directory")
    one = p.add_mutually_exclusive_group()
    one.add_argument("--home", action="store_true", help="start at Projects without selecting an AI workspace")
    one.add_argument("--recent", action="store_true", help="list local project folders without preview images")
    one.add_argument("--open-recent", metavar="ID", help="open a previously verified recent project by ID")
    one.add_argument("--new", metavar="NAME", help="create a new empty project")
    one.add_argument("--sample", action="store_true", help="create a working gearbox example in a fresh project")
    p.add_argument("--projects-dir", type=Path, help="parent for new projects, default ~/CAD_For_AI")
    one.add_argument("--url", action="store_true", help="get a fresh link from a running project viewer")
    one.add_argument("--self-test", action="store_true", help="test the UI, local API and isolated CAD export")
    one.add_argument("--trust", type=Path, help="confirm local execution for a reviewed project and descendants")
    one.add_argument("--untrust", type=Path, help="remove a project from the local trust list")


def run(args: argparse.Namespace) -> int:
    import html
    import os
    import sys
    import threading
    import time
    import webbrowser

    from cad_for_ai import __version__
    from cad_for_ai.cli.format import dumps_line, write_line
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.workspace import Workspace
    from cad_for_ai.viewer.jobs import ViewerError
    from cad_for_ai.viewer.server import STATIC, Server

    if not 0 <= args.port <= 65535:
        raise CadError("E_PARAM_RANGE", "invalid viewer port", "use 0 for automatic assignment", param="port")
    static = args.static or STATIC
    creating = args.new is not None or args.sample
    if (args.path and (creating or args.home or args.recent or args.open_recent is not None)) or (
        args.projects_dir and (args.url or args.trust or args.untrust or args.self_test)
    ):
        raise CadError(
            "E_PARAM_CONFLICT", "ambiguous project path", "use --projects-dir DIR when opening or creating a project"
        )
    if args.recent:
        from cad_for_ai.viewer.home import recent

        items = recent(thumbnails=False)
        parent = (args.projects_dir or Path.home() / "CAD_For_AI").expanduser().absolute()
        if args.json:
            write_line(dumps_line({"items": items, "projectsDir": parent.as_posix()}))
        else:
            for item in items:
                marker = "" if item["available"] else " (unavailable)"
                write_line(f"{item['id']}  {item['path']}{marker}")
        return 0
    if args.home and args.app != "browser":
        raise CadError("E_PARAM_CONFLICT", "--home is a browser option", "use the desktop project picker")
    if args.url:
        from cad_for_ai.viewer.diagnostics import fresh_link

        record = fresh_link(args.path, args.port)
        write_line(dumps_line(record) if args.json else record["url"])
        return 0
    if args.trust or args.untrust:
        from cad_for_ai.core import link
        from cad_for_ai.core.workspace import _unsuitable

        path = (args.trust or args.untrust).resolve()
        if args.trust:
            if not path.is_dir() or _unsuitable(path, implicit=True):
                raise CadError("E_PARAM_RANGE", "unsuitable trust target", "name an existing project directory")
            print(
                f"Trust {path} and its subfolders? Local plugins, scripts and configured tools can run as you. "
                "Only trust code you have reviewed. Type TRUST to continue.",
                file=sys.stderr,
            )
            if not sys.stdin.isatty() or sys.stdin.readline().strip() != "TRUST":
                raise CadError("E_VIEW_CONFIRM", "trust unchanged", "confirm in an interactive terminal")
        link.set_trusted(path, bool(args.trust))
        write_line(dumps_line({"folder": path.as_posix(), "trusted": link.trusted(path)}))
        return 0
    if args.self_test:
        from cad_for_ai.viewer.diagnostics import self_test

        try:
            write_line(dumps_line(self_test(static)))
        except (OSError, ValueError, ViewerError) as err:
            write_line(dumps_line({"ok": False, "error": str(err), "fix": "check dependencies and build viewer/web"}))
            return 4
        return 0
    if not (static / "index.html").is_file() and not args.json:
        raise CadError("E_DEP_MISSING", "viewer assets are missing", "run npm ci and npm run build in viewer/web")
    try:
        if creating:
            from cad_for_ai.viewer.samples import new_project

            path = new_project(args.projects_dir or Path.home() / "CAD_For_AI", args.new)
        elif args.open_recent is not None:
            from cad_for_ai.viewer.home import resolve_recent

            path = resolve_recent(args.open_recent)
        elif args.home:
            path = None
        elif args.path is not None:
            path = args.path
        else:
            from cad_for_ai.core.workspace import _ancestor

            # A casual launch outside a project must not claim the current
            # directory for an AI, or start scanning an unrelated folder.
            marked = _ancestor(Path.cwd())
            pinned = os.environ.get("CADFORAI_WORKSPACE") or os.environ.get("CADFORAI_START_DIR")
            path = Workspace.find().root if marked or pinned or args.app != "browser" else None
        server = Server(path, port=args.port, app=args.app, static=static, projects_dir=args.projects_dir)
    except (OSError, ValueError) as err:
        raise CadError("E_PARAM_RANGE", str(err), "pass a local project or a supported CAD model") from err
    with server:
        if args.sample:
            try:
                server.project.save("sample", {})
            except ViewerError as err:
                raise CadError(err.error["code"], err.error["msg"], err.error["fix"]) from err
        server.timeout = 0.4
        stop = threading.Event()

        def issue():
            link = server.issue_url()
            if args.json:
                write_line(
                    dumps_line(
                        {
                            "url": link,
                            "port": server.server_port,
                            "pid": os.getpid(),
                            "protocol": 1,
                            "engine": __version__,
                            **({"project": path.as_posix()} if creating or args.open_recent is not None else {}),
                            **({"home": True} if path is None else {}),
                        }
                    )
                )
            else:
                write_line(link)
            return link

        def watch():
            for _ in sys.stdin:
                if not args.lifeline:
                    issue()
            if args.lifeline:
                stop.set()

        url = issue()
        if not (args.no_open or args.json):
            # A private temporary redirect avoids putting credentials in a browser process command line.
            redirect = server.project.temp / "open.html"
            redirect.write_text(
                '<meta name="referrer" content="no-referrer"><meta http-equiv="refresh" content="0;url='
                + html.escape(url, quote=True)
                + '">',
                encoding="utf-8",
            )
            webbrowser.open(redirect.as_uri())
        if args.lifeline or sys.stdin.isatty():
            threading.Thread(target=watch, daemon=True).start()
        try:
            while not stop.is_set():
                server.handle_request()
                if not sys.stdin.isatty() and not args.lifeline and time.monotonic() - server.last_seen > 1800:
                    break
        except KeyboardInterrupt:
            pass
    return 0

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
    p.add_argument("--reuse", action="store_true", help="reopen a matching browser viewer or start one")
    p.add_argument("--idle-seconds", type=int, help="inactivity limit for a new viewer or --stop-idle")
    p.add_argument("--yes", action="store_true", help="apply the requested stop after reviewing the list")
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
    one.add_argument("--list", action="store_true", help="list live local viewers without login links")
    one.add_argument("--stop", metavar="ID", help="review stopping the disconnected browser viewer with this ID")
    one.add_argument(
        "--stop-idle", action="store_true", help="review stopping disconnected viewers idle for 30 minutes"
    )
    one.add_argument("--stop-all", action="store_true", help="review stopping all disconnected browser viewers")
    one.add_argument("--self-test", action="store_true", help="test the UI, local API and isolated CAD export")
    one.add_argument(
        "--check-slicer",
        choices=("orca", "prusa"),
        help="test one local slicer selected by executable path and SHA-256 in the launch environment",
    )
    one.add_argument("--trust", type=Path, help="confirm local execution for a reviewed project and descendants")
    one.add_argument("--untrust", type=Path, help="remove a project from the local trust list")


def _manage(args: argparse.Namespace) -> int:
    from cad_for_ai.cli.format import dumps_line, write_line
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.viewer import instances

    peers = instances.discover()
    ids = {row["id"] for _, row in peers}
    if args.stop is not None:
        if args.stop not in ids:
            raise CadError("E_REF_NOT_FOUND", "no viewer with that ID", "run cadforai view --list")
        ids = {args.stop}
    if args.list:
        rows = [row for _, row in peers]
    else:
        idle = (args.idle_seconds or instances.DEFAULT_IDLE) if args.stop_idle else 0
        rows = instances.stop(peers, ids, apply=args.yes, idle=idle)
    if args.json:
        write_line(dumps_line({"viewers": rows, "preview": not args.list and not args.yes}))
    else:
        if not rows:
            write_line("No running viewers found.")
        for row in rows:
            marker = "  AI folder" if row["ai_folder"] else ""
            status = row.get("status") or instances.protection(row, 0) or "ready"
            label = "".join(c if c.isprintable() else "?" for c in row["path"] or row["name"])
            write_line(
                f"{row['id']}  {row['app']}  {label}  {row['engine']}  port {row['port']}  "
                f"{row['clients']} connected  idle {row['idle_s']}s  {status}{marker}"
            )
        if any(row.get("status") == "would_stop" for row in rows):
            write_line("Preview only. Add --yes to stop eligible viewers. Use --stop ID for one viewer.")
    if args.yes and args.stop is not None and rows[0]["status"] != "stopping":
        return 1
    return 0


def run(args: argparse.Namespace) -> int:
    import os
    import sys
    import threading
    import webbrowser

    from cad_for_ai import __version__
    from cad_for_ai.cli.format import dumps_line, write_line
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.workspace import Workspace
    from cad_for_ai.viewer.instances import DEFAULT_IDLE, Controller, launch_guard, reuse
    from cad_for_ai.viewer.jobs import ViewerError
    from cad_for_ai.viewer.server import STATIC, Server

    if not 0 <= args.port <= 65535:
        raise CadError("E_PARAM_RANGE", "invalid viewer port", "use 0 for automatic assignment", param="port")
    static = args.static or STATIC
    creating = args.new is not None or args.sample
    stopping = args.stop is not None or args.stop_idle or args.stop_all
    managed = args.list or stopping
    separate = args.url or args.trust or args.untrust or args.self_test or args.recent or args.check_slicer
    if args.idle_seconds is not None and args.idle_seconds < 1:
        raise CadError("E_PARAM_RANGE", "invalid idle duration", "use a positive number of seconds")
    if (
        (args.yes and not stopping)
        or (managed and (args.path or args.port or args.projects_dir or args.static or args.no_open or args.lifeline))
        or (args.reuse and (managed or separate or creating or args.static or args.lifeline or args.projects_dir))
        or (args.idle_seconds is not None and (separate or args.lifeline or (managed and not args.stop_idle)))
        or (args.app == "desktop" and (managed or args.reuse or args.idle_seconds is not None))
    ):
        raise CadError("E_PARAM_CONFLICT", "incompatible viewer options", "check cadforai view --help")
    if managed:
        return _manage(args)
    if args.check_slicer:
        if args.path or args.projects_dir or args.static or args.port or args.lifeline or args.app != "browser":
            raise CadError("E_PARAM_CONFLICT", "The slicer check runs in a temporary project.", "Omit viewer options.")
        from cad_for_ai.viewer.slicing import probe_portable

        write_line(dumps_line(probe_portable(args.check_slicer)))
        return 0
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
        idle = args.idle_seconds
        if idle is None and not args.lifeline and args.app == "browser" and (args.reuse or not sys.stdin.isatty()):
            idle = DEFAULT_IDLE
        with launch_guard(args.reuse):
            if args.reuse:
                existing = reuse(path, args.port, open_browser=not (args.no_open or args.json))
                if existing is not None:
                    if existing["status"] == "attached":
                        write_line(f"Viewer {existing['id']} already has an open tab.")
                    else:
                        write_line(dumps_line(existing) if args.json else existing["url"])
                    return 0
            server = Server(path, port=args.port, app=args.app, static=static, projects_dir=args.projects_dir)
            server.controller = Controller(server, idle)
    except (OSError, ValueError) as err:
        raise CadError("E_PARAM_RANGE", str(err), "pass a local project or a supported CAD model") from err
    with server:
        if args.sample:
            try:
                server.project.save("sample", {})
            except ViewerError as err:
                raise CadError(err.error["code"], err.error["msg"], err.error["fix"]) from err
        server.timeout = 0.4
        stop = server.stopping
        native = None
        if args.app == "desktop" and args.json and args.lifeline and not server.project.file:
            from cad_for_ai.viewer.desktop_control import FolderReview

            native = FolderReview(server)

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
                            "id": server.project.inst,
                            **({"folderReview": 1} if native else {}),
                            **({"reused": False} if args.reuse else {}),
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
            try:
                for line in sys.stdin:
                    if not args.lifeline:
                        issue()
                    elif native and (reply := native.request(line)) is not None:
                        write_line(dumps_line(reply))
            finally:
                if args.lifeline:
                    stop.set()

        url = issue()
        if not (args.no_open or args.json):
            webbrowser.open(server.redirect(url))
        if args.lifeline or sys.stdin.isatty():
            threading.Thread(target=watch, daemon=True).start()
        try:
            while not stop.is_set():
                server.handle_request()
                if server.controller.expire():
                    break
        except KeyboardInterrupt:
            pass
    return 0

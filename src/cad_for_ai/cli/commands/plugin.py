"""`cadforai plugin new|test|ls|pack|index` (sections 5.1, 7.4, 7.6 and 7.7).

    cadforai plugin new NAME --kind calc|measure|check|build|format|tool|rules|composite [--implements OP]
                             [--package] [--dir DIR] [--force]
    cadforai plugin test TARGET [--areas a,b] [--timing] [--no-tests] [--max-examples N]
    cadforai plugin ls
    cadforai plugin pack DIR [--out DIR] [--force]
    cadforai plugin index [WORDS...] [--refresh [--from URL|FILE]]

`test` runs the contract kit (cad_for_ai.plugins.contract) on a plugin file, directory, distribution or op name,
then the target's own tests with pytest (-p cad_for_ai.testing.pytest_plugin); it needs the plugin-dev extra and
exits 0 when everything passes, 1 otherwise. Every answer is one compact JSON line.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

__all__ = ["HELP", "NAME", "add_arguments", "run"]

NAME = "plugin"
HELP = "plugin kit: new (scaffold), test (contract kit), ls, pack, index"
_KINDS = ("calc", "measure", "check", "build", "format", "tool", "rules", "composite")
_DEV = ("pytest", "hypothesis", "jsonschema")


def add_arguments(p: argparse.ArgumentParser) -> None:
    """Add this command's sub-commands and their arguments."""
    from cad_for_ai.cli.args import add_common_flags

    sub = p.add_subparsers(dest="action", metavar="new|test|ls|pack|index")
    new = sub.add_parser("new", help="write a plugin scaffold (op + test, or a whole package)")
    new.add_argument("name", help="x.<plugin>.<op>, x.<plugin> or <plugin>")
    new.add_argument("--kind", choices=_KINDS, default="calc", help="what to generate (default calc)")
    new.add_argument("--implements", metavar="OP", help="a reserved contract to implement (cadforai ops --planned)")
    new.add_argument("--package", action="store_true", help="write a distribution cadforai-<plugin>/")
    new.add_argument("--dir", metavar="DIR", help="workspace root, or where the package directory goes")
    new.add_argument("--force", action="store_true", help="overwrite existing files")
    add_common_flags(new)
    test = sub.add_parser("test", help="run the contract kit and the plugin's own tests")
    test.add_argument("target", help="a plugin file or directory, a distribution or an op name")
    test.add_argument("--areas", metavar="A,B", help="only these kit areas (spec,import,schema,run,errors,...)")
    test.add_argument("--timing", action="store_true", help="also check the import time budget (0.3 s)")
    test.add_argument("--no-tests", action="store_true", help="skip the plugin's own tests")
    test.add_argument("--max-examples", type=int, default=20, help="hypothesis draws per op (default 20)")
    add_common_flags(test)
    ls = sub.add_parser("ls", help="list the plugins: name, origin, status, ops, domains")
    add_common_flags(ls)
    pack = sub.add_parser("pack", help="turn a workspace plugin into a distribution")
    pack.add_argument("dir", help="cadforai_plugins/<plugin>.py, or a directory with one plugin file")
    pack.add_argument("--out", metavar="DIR", help="where cadforai-<plugin>/ goes (default the current directory)")
    pack.add_argument("--force", action="store_true", help="overwrite existing files")
    add_common_flags(pack)
    index = sub.add_parser("index", help="search the plugin index; --refresh fetches it (never automatic)")
    index.add_argument("words", nargs="*", help="words to search for (name, ops, implements, summary)")
    index.add_argument("--refresh", action="store_true", help="fetch the current index into the per-user data dir")
    index.add_argument("--from", dest="source", metavar="URL|FILE", help="where --refresh reads the index")
    add_common_flags(index)


def run(args: argparse.Namespace) -> int:
    """Run the sub-command and return its exit code (section 5.1)."""
    from cad_for_ai.cli.args import UsageError

    action = getattr(args, "action", None)
    handlers = {"new": _new, "test": _test, "ls": _ls, "pack": _pack, "index": _index}
    if action not in handlers:
        raise UsageError(
            "cadforai plugin needs a sub-command: new, test, ls, pack or index",
            code="E_PARAM_MISSING",
            fix="cadforai plugin new x.<plugin>.<op> --kind calc",
            param="action",
        )
    return int(handlers[action](args))


def _write(obj: Any) -> None:
    from cad_for_ai.cli.format import dumps_line, write_line

    write_line(dumps_line(obj))


def _new(args: argparse.Namespace) -> int:
    from cad_for_ai.cli import prepare, say_folder, workspace_root
    from cad_for_ai.plugins import scaffold

    if args.implements:
        prepare(args)
    dest = Path(args.dir) if args.dir else (None if args.package else workspace_root(args.ws))
    files = scaffold.new_plugin(
        args.name,
        kind=args.kind,
        implements=args.implements,
        package=bool(args.package),
        dest=dest,
        force=bool(args.force),
    )
    base = dest or Path.cwd()
    shown = scaffold.describe_files(files, base)
    pn = scaffold.parse_name(args.name, kind=args.kind, implements=args.implements)
    plugin_file = next((f for f in shown if f.endswith((".py", ".json")) and "test_" not in f), shown[0])
    nxt = []
    if args.package:  # the distribution is tested once installed (the command is shown, never run)
        package_dir = shown[0].split("/")[0] if shown else f"cadforai-{pn.plugin.replace('_', '-')}"
        nxt.append(f'pip install -e "./{package_dir}[test]"')
        nxt.append(f"cadforai plugin test {pn.plugin}")
    else:
        if pn.op:
            nxt.append(f"cadforai describe {pn.full}")
        nxt.append(f"cadforai plugin test {plugin_file}")
    out = {"ok": True, "files": shown, "next": nxt}
    _write(out if args.dir or args.package else say_folder(out, args.ws))
    return 0


def _missing_dev() -> list[str]:
    return [m for m in _DEV if importlib.util.find_spec(m) is None]


def _test(args: argparse.Namespace) -> int:
    from cad_for_ai.cli import prepare
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.plugins.contract import load_target, run_kit

    missing = _missing_dev()
    if missing:
        raise CadError(
            "E_DEP_MISSING",
            f"cadforai plugin test needs {', '.join(missing)} (the plugin-dev extra)",
            'pip install "cad-for-ai[plugin-dev]"',
        )
    root = prepare(args)
    areas = [a.strip() for a in args.areas.split(",") if a.strip()] if args.areas else None
    try:
        report = run_kit(
            args.target, areas=areas, timing=bool(args.timing), max_examples=max(0, args.max_examples), base=root
        )
    except ValueError as exc:
        raise CadError("E_PARAM_RANGE", str(exc), "pass areas from the list", param="areas") from None
    if not args.no_tests:
        loaded = report.loaded if report.loaded is not None else load_target(args.target, base=root)
        tests = loaded.tests
        report.tests = run_own_tests(tests, loaded.path or args.target) if tests else None
    _write(report.to_dict())
    return 0 if report.ok else 1


def run_own_tests(tests: list[Path], target: str | Path, *, timeout_s: float = 900.0) -> dict[str, Any]:
    """Run a plugin's own tests with pytest in a fresh interpreter (-p cad_for_ai.testing.pytest_plugin, the
    target on CADFORAI_PLUGIN_PATH); {"exit", "summary", "files"}."""
    env = dict(os.environ)
    path = Path(str(target))
    if path.exists():
        extra = str(path.resolve())
        env["CADFORAI_PLUGIN_PATH"] = os.pathsep.join(p for p in (extra, env.get("CADFORAI_PLUGIN_PATH", "")) if p)
    env["PYTHONIOENCODING"] = "utf-8"
    files = [str(t.resolve()) for t in tests]
    root = Path(files[0]).parent
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "cad_for_ai.testing.pytest_plugin",
        "-p",
        "no:cacheprovider",
        "--import-mode=importlib",
        f"--rootdir={root}",
        *files,
    ]
    try:
        proc = subprocess.run(
            cmd,
            cwd=root,
            env=env,
            capture_output=True,
            timeout=timeout_s,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return {"exit": 6, "summary": f"timed out after {timeout_s:g} s", "files": [Path(f).name for f in files]}
    lines = [ln.strip() for ln in (proc.stdout or b"").decode("utf-8", "replace").splitlines() if ln.strip()]
    summary = lines[-1] if lines else f"exit {proc.returncode}"
    return {"exit": proc.returncode, "summary": summary[:160], "files": [Path(f).name for f in files]}


def _ls(args: argparse.Namespace) -> int:
    from cad_for_ai.cli import prepare
    from cad_for_ai.core.registry import active
    from cad_for_ai.plugins.loader import records

    prepare(args)
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for rec in records():
        seen.add((rec.name, rec.origin))
        row: dict[str, Any] = {"name": rec.name, "origin": rec.origin, "status": rec.status, "ops": list(rec.ops)}
        if rec.domains:
            row["domains"] = list(rec.domains)
        if rec.error:
            row["error"] = rec.error
        if rec.log:
            row["log"] = rec.log
        rows.append(row)
    for rec in active().plugin_records:
        key = (str(rec.get("name")), str(rec.get("origin")))
        if key not in seen:
            rows.append({k: v for k, v in rec.items() if k in ("name", "origin", "status", "ops", "error") and v})
    _write({"plugins": rows})
    return 0


def _pack(args: argparse.Namespace) -> int:
    from cad_for_ai.plugins import scaffold

    dest = Path(args.out) if args.out else Path.cwd()
    files = scaffold.pack(args.dir, dest=dest, force=bool(args.force))
    _write({"ok": True, "files": scaffold.describe_files(files, dest)})
    return 0


def _index(args: argparse.Namespace) -> int:
    from cad_for_ai.plugins import index

    if args.refresh:
        path, idx = index.refresh(args.source)
        _write({"ok": True, "refreshed": path.as_posix(), "plugins": len(idx.plugins), "updated": idx.updated})
        return 0
    idx = index.load_index()
    words = " ".join(args.words or ())
    found = index.search(words, idx) if words.strip() else list(idx.plugins)
    out: dict[str, Any] = {"origin": idx.origin, "updated": idx.updated, "n": len(found)}
    out["plugins"] = [dict(e.to_dict(), install=e.install_command()) for e in found[:50]]
    if idx.problems:
        out["problems"] = list(idx.problems[:5])
    _write(out)
    return 0

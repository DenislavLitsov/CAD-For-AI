"""Regenerate the build123d environment marker from the cadquery-ocp-novtk wheel tags (decision D2, section 2.2).

build123d is a default dependency only where OCP wheels exist. This tool reads the wheel file names of the pinned
cadquery-ocp-novtk release, maps their tags to (sys_platform, platform_machine) pairs and Python versions, and
prints the requirement line for pyproject.toml, for example:

    build123d>=0.14,<0.16; python_version >= '3.11' and python_version < '3.15' and ((sys_platform == 'win32' and
    platform_machine == 'AMD64') or (sys_platform == 'linux' and platform_machine == 'x86_64') or (...))

Usage (Python 3.10+, standard library only):
    python tools/ocp_marker.py [--version 8.0.1] [--files FILE]     print the requirement line
    python tools/ocp_marker.py --check [--pyproject PATH] [...]     exit 1 when pyproject.toml's marker differs
    python tools/ocp_marker.py --expect-brep [--pyproject PATH]     print true/false: does pyproject's marker select
                                                                    build123d for this interpreter (smoke jobs)

The wheel list comes from the PyPI JSON API (https://pypi.org/pypi/cadquery-ocp-novtk/json; the newest release of
the pinned minor 8.0 unless --version is given), or from --files: a JSON file holding either that API's answer or a
list of wheel file names (offline use and tests). Only manylinux wheels count for Linux (a marker cannot tell glibc
from musl); Python versions are limited to 3.11-3.14, the B-rep range of section 2.2.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

PACKAGE = "cadquery-ocp-novtk"
PINNED_MINOR = "8.0"
REQUIREMENT = "build123d>=0.14,<0.16"
PY_RANGE = (11, 14)  # B-rep on Python 3.11-3.14
# marker order of the platform alternatives
PLATFORMS = (
    ("win32", "AMD64"),
    ("win32", "ARM64"),
    ("linux", "x86_64"),
    ("linux", "aarch64"),
    ("darwin", "arm64"),
    ("darwin", "x86_64"),
)
_WHEEL_RE = re.compile(
    r"^(?P<name>[^-]+)-(?P<ver>[^-]+)(?:-(?P<build>\d[^-]*))?-(?P<py>[^-]+)-(?P<abi>[^-]+)-(?P<plat>[^-]+)\.whl$"
)


# ---------------------------------------------------------------------------------------------------------------
# wheel tags -> marker


def platform_pairs(tag: str) -> set[tuple[str, str]]:
    """The (sys_platform, platform_machine) pairs one wheel platform tag installs on."""
    out: set[tuple[str, str]] = set()
    if tag in ("win_amd64",):
        out.add(("win32", "AMD64"))
    elif tag == "win_arm64":
        out.add(("win32", "ARM64"))
    elif tag.startswith(("manylinux", "linux_")) and not tag.startswith("linux_armv"):
        for arch in ("x86_64", "aarch64"):
            if tag.endswith("_" + arch):
                out.add(("linux", arch))
    elif tag.startswith("macosx_"):
        if tag.endswith("_arm64"):
            out.add(("darwin", "arm64"))
        elif tag.endswith("_x86_64"):
            out.add(("darwin", "x86_64"))
        elif tag.endswith("_universal2"):
            out |= {("darwin", "arm64"), ("darwin", "x86_64")}
    return out


def python_minors(py_tag: str, abi_tag: str) -> set[int]:
    """The Python 3 minor versions (within 3.11-3.14) one wheel's python/abi tags install on."""
    lo, hi = PY_RANGE
    out: set[int] = set()
    for part in py_tag.split("."):
        match = re.match(r"^cp3(\d+)$", part)
        if match:
            minor = int(match.group(1))
            if "abi3" in abi_tag.split("."):
                out |= set(range(max(minor, lo), hi + 1))
            elif lo <= minor <= hi:
                out.add(minor)
        elif part in ("py3", "py2.py3"):
            out |= set(range(lo, hi + 1))
    return out


def support(files: Iterable[str]) -> dict[tuple[str, str], set[int]]:
    """(sys_platform, platform_machine) -> the Python minors with a wheel, from wheel file names."""
    out: dict[tuple[str, str], set[int]] = {}
    for name in files:
        match = _WHEEL_RE.match(Path(name).name)
        if not match:
            continue
        minors = python_minors(match.group("py"), match.group("abi"))
        if not minors:
            continue
        for plat in match.group("plat").split("."):
            for pair in platform_pairs(plat):
                out.setdefault(pair, set()).update(minors)
    return out


def _versions_text(minors: Sequence[int]) -> str:
    ordered = sorted(minors)
    if ordered == list(range(ordered[0], ordered[-1] + 1)):
        return f"python_version >= '3.{ordered[0]}' and python_version < '3.{ordered[-1] + 1}'"
    return "(" + " or ".join(f"python_version == '3.{m}'" for m in ordered) + ")"


def _pair_text(pair: tuple[str, str]) -> str:
    return f"(sys_platform == '{pair[0]}' and platform_machine == '{pair[1]}')"


def marker(files: Iterable[str]) -> str:
    """The environment marker of the wheels in `files`; one version range when every platform has the same
    Python versions, else one alternative per group of platforms."""
    found = support(files)
    if not found:
        raise ValueError(f"no {PACKAGE} wheel for Python 3.{PY_RANGE[0]}-3.{PY_RANGE[1]} in the file list")
    order = {pair: i for i, pair in enumerate(PLATFORMS)}
    pairs = sorted(found, key=lambda p: (order.get(p, len(order)), p))
    groups: dict[tuple[int, ...], list[tuple[str, str]]] = {}
    for pair in pairs:
        groups.setdefault(tuple(sorted(found[pair])), []).append(pair)
    texts = []
    for minors, members in groups.items():
        alternatives = " or ".join(_pair_text(p) for p in members)
        texts.append(f"{_versions_text(minors)} and ({alternatives})")
    if len(texts) == 1:
        return texts[0]
    return " or ".join(f"({t})" for t in texts)


def requirement(files: Iterable[str]) -> str:
    """The pyproject.toml dependency line for build123d."""
    return f"{REQUIREMENT}; {marker(files)}"


# ---------------------------------------------------------------------------------------------------------------
# pyproject.toml and marker evaluation


def pyproject_marker(text: str) -> str:
    """The marker of the build123d entry of [project] dependencies (regex: Python 3.10 has no tomllib)."""
    block = re.search(r"^dependencies\s*=\s*\[(.*?)^\]", text, re.MULTILINE | re.DOTALL)
    if block is None:
        raise ValueError("pyproject.toml has no [project] dependencies list")
    for match in re.finditer(r'"(build123d[^"]*)"', block.group(1)):
        if ";" in match.group(1):
            return match.group(1).split(";", 1)[1].strip()
    raise ValueError("pyproject.toml lists no build123d dependency with an environment marker")


def _norm(text: str) -> str:
    return " ".join(text.replace('"', "'").split())


def _tokens(text: str) -> list[str]:
    out = re.findall(r"\(|\)|==|!=|>=|<=|<|>|'[^']*'|\"[^\"]*\"|[A-Za-z_][A-Za-z0-9_.]*", text)
    rebuilt = "".join(out)
    if rebuilt != "".join(text.split()):
        raise ValueError(f"cannot read the marker {text!r}")
    return out


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", text))


def evaluate(marker_text: str, env: Mapping[str, str]) -> bool:
    """Evaluate a marker of the form this tool writes (and/or, parentheses, python_version comparisons, equality
    of sys_platform and platform_machine) for `env`."""
    tokens = _tokens(marker_text)
    pos = 0

    def peek() -> str | None:
        return tokens[pos] if pos < len(tokens) else None

    def take() -> str:
        nonlocal pos
        pos += 1
        return tokens[pos - 1]

    def value(tok: str) -> str:
        if tok[:1] in "'\"":
            return tok[1:-1]
        if tok not in env:
            raise ValueError(f"unknown marker variable {tok!r}")
        return env[tok]

    def compare() -> bool:
        if peek() == "(":
            take()
            result = disjunction()
            if take() != ")":
                raise ValueError("unbalanced parentheses in the marker")
            return result
        left_tok, op, right_tok = take(), take(), take()
        left, right = value(left_tok), value(right_tok)
        if "python_version" in (left_tok, right_tok) and op not in ("==", "!="):
            a, b = _version(left), _version(right)
        else:
            a, b = left, right  # type: ignore[assignment]
        ops = {"==": a == b, "!=": a != b, ">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b}
        if op not in ops:
            raise ValueError(f"unknown marker operator {op!r}")
        return ops[op]

    def conjunction() -> bool:
        result = compare()
        while peek() == "and":
            take()
            result = compare() and result
        return result

    def disjunction() -> bool:
        result = conjunction()
        while peek() == "or":
            take()
            result = conjunction() or result
        return result

    result = disjunction()
    if pos != len(tokens):
        raise ValueError(f"unexpected {tokens[pos]!r} in the marker")
    return result


def this_environment() -> dict[str, str]:
    """The marker variables of the running interpreter."""
    return {
        "python_version": f"{sys.version_info[0]}.{sys.version_info[1]}",
        "sys_platform": sys.platform,
        "platform_machine": platform.machine(),
    }


# ---------------------------------------------------------------------------------------------------------------
# wheel lists


def _files_from(data: Any, version: str | None) -> list[str]:
    if isinstance(data, list):
        return [str(x) for x in data]
    releases = data.get("releases") if isinstance(data, Mapping) else None
    if isinstance(releases, Mapping):
        if version is None:
            candidates = [v for v in releases if v == PINNED_MINOR or v.startswith(PINNED_MINOR + ".")]
            candidates = [v for v in candidates if releases[v] and re.match(r"^\d+(\.\d+)*$", v)]
            if not candidates:
                raise ValueError(f"no {PACKAGE} {PINNED_MINOR}.x release with files")
            version = max(candidates, key=_version)
        return [f["filename"] for f in releases.get(version) or () if str(f.get("filename", "")).endswith(".whl")]
    urls = data.get("urls") if isinstance(data, Mapping) else None
    if isinstance(urls, list):
        return [f["filename"] for f in urls if str(f.get("filename", "")).endswith(".whl")]
    raise ValueError("unrecognised wheel list: expected a list of file names or a PyPI JSON answer")


def wheel_files(files: str | None = None, version: str | None = None) -> list[str]:
    """Wheel file names from --files, else from the PyPI JSON API."""
    if files is not None:
        return _files_from(json.loads(Path(files).read_text(encoding="utf-8")), version)
    from urllib.request import urlopen

    url = f"https://pypi.org/pypi/{PACKAGE}/json"
    with urlopen(url, timeout=60) as answer:
        return _files_from(json.loads(answer.read().decode("utf-8")), version)


def main(argv: Sequence[str] | None = None) -> int:
    """Print the requirement line, check pyproject.toml (--check) or evaluate its marker here (--expect-brep)."""
    parser = argparse.ArgumentParser(prog="python tools/ocp_marker.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--version", help=f"{PACKAGE} release (default: the newest {PINNED_MINOR}.x)")
    parser.add_argument("--files", help="JSON file: a PyPI JSON answer or a list of wheel file names")
    parser.add_argument("--pyproject", default=str(Path(__file__).resolve().parent.parent / "pyproject.toml"))
    parser.add_argument("--check", action="store_true", help="exit 1 when pyproject.toml's marker differs")
    parser.add_argument("--expect-brep", action="store_true", help="print whether build123d installs here")
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    if args.expect_brep:
        text = Path(args.pyproject).read_text(encoding="utf-8")
        print("true" if evaluate(pyproject_marker(text), this_environment()) else "false")
        return 0
    line = requirement(wheel_files(args.files, args.version))
    if not args.check:
        print(line)
        return 0
    current = pyproject_marker(Path(args.pyproject).read_text(encoding="utf-8"))
    wanted = line.split(";", 1)[1].strip()
    if _norm(current) == _norm(wanted):
        print("pyproject.toml marker is current")
        return 0
    print(f"pyproject.toml marker differs from the wheel tags:\n  current: {current}\n  wanted:  {wanted}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

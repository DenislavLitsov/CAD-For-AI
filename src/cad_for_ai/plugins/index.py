"""The plugin index (section 7.4): known plugin distributions, what they implement and their contract-kit status.

`ecosystem/plugins.json` in the repository is the index; the wheel ships a snapshot of it as
`cad_for_ai/data/plugin_index.json`. `cadforai plugin index --refresh` (never automatic) fetches the current index
into the per-user data directory, which then takes precedence over the snapshot. The variable CADFORAI_PLUGIN_INDEX
names another index file (offline mirrors, tests). Install commands are shown, never run.

Format (schema plugin-index-1, registered here):

    {"cadforai": 1, "updated": "2026-12-11", "plugins": [{"name": "femodal", "pypi": "cadforai-femodal",
     "namespace": "x.femodal", "ops": ["x.femodal.modal"], "implements": ["fe.modal"], "kit": "pass",
     "core": "0.1", "repo": "https://...", "domains": ["Finite elements"], "summary": "..."}]}

`kit` is the plugin's contract-kit status (pass, fail or unknown) at the core version `core`.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cad_for_ai.core.schemas import register_schema

__all__ = [
    "DEFAULT_SOURCE",
    "INDEX_ENV",
    "SCHEMA",
    "IndexEntry",
    "PluginIndex",
    "index_schema",
    "install_hints",
    "load_index",
    "not_implemented_fix",
    "parse_index",
    "providers",
    "refresh",
    "refreshed_path",
    "search",
    "snapshot_path",
]

SCHEMA = "plugin-index-1"
INDEX_ENV = "CADFORAI_PLUGIN_INDEX"
SOURCE_ENV = "CADFORAI_PLUGIN_INDEX_URL"
DEFAULT_SOURCE = "https://raw.githubusercontent.com/DenislavLitsov/CAD-For-AI/main/ecosystem/plugins.json"
KIT_STATUSES = ("pass", "fail", "unknown")
_NAME_RE = r"^[a-z][a-z0-9_]*$"
_OP_RE = r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*){1,2}$"
_PYPI_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def index_schema() -> dict[str, Any]:
    """The JSON Schema 2020-12 of the plugin index (plugin-index-1)."""
    entry = {
        "type": "object",
        "required": ["name", "pypi", "namespace", "ops"],
        "additionalProperties": False,
        "properties": {
            "name": {"type": "string", "pattern": _NAME_RE},
            "pypi": {"type": "string", "pattern": _PYPI_RE.pattern},
            "namespace": {"type": "string", "pattern": r"^x\.[a-z][a-z0-9_]*$"},
            "ops": {"type": "array", "items": {"type": "string", "pattern": _OP_RE}},
            "implements": {"type": "array", "items": {"type": "string", "pattern": _OP_RE}},
            "kit": {"type": "string", "enum": list(KIT_STATUSES)},
            "core": {"type": "string"},
            "repo": {"type": "string"},
            "domains": {"type": "array", "items": {"type": "string"}},
            "summary": {"type": "string"},
        },
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://cad-for-ai.dev/schemas/plugin-index-1.json",
        "title": "CAD_For_AI plugin index",
        "type": "object",
        "required": ["cadforai", "plugins"],
        "properties": {
            "cadforai": {"type": "integer", "enum": [1]},
            "updated": {"type": "string"},
            "source": {"type": "string"},
            "plugins": {"type": "array", "items": entry},
        },
    }


register_schema(SCHEMA, index_schema)


@dataclass(frozen=True)
class IndexEntry:
    """One known plugin distribution."""

    name: str
    pypi: str
    namespace: str
    ops: tuple[str, ...] = ()
    implements: tuple[str, ...] = ()
    kit: str = "unknown"
    core: str = ""
    repo: str = ""
    domains: tuple[str, ...] = ()
    summary: str = ""

    def install_command(self) -> str:
        """The command that installs it (shown to agents, never run)."""
        return f"pip install {self.pypi}"

    def hint(self) -> str:
        """`pip install cadforai-femodal (kit pass, core 0.1)`: the install command with the kit status."""
        status = f"kit {self.kit}" + (f", core {self.core}" if self.core else "")
        return f"{self.install_command()} ({status})"

    def to_dict(self) -> dict[str, Any]:
        """The entry as stored in the index (empty fields omitted)."""
        out: dict[str, Any] = {"name": self.name, "pypi": self.pypi, "namespace": self.namespace, "ops": list(self.ops)}
        for key in ("implements", "domains"):
            value = getattr(self, key)
            if value:
                out[key] = list(value)
        for key in ("kit", "core", "repo", "summary"):
            value = getattr(self, key)
            if value:
                out[key] = value
        return out


@dataclass(frozen=True)
class PluginIndex:
    """A loaded index: its entries, where it came from and when it was last updated."""

    plugins: tuple[IndexEntry, ...] = ()
    origin: str = ""  # "snapshot", "refreshed", "env" or a path
    updated: str = ""
    problems: tuple[str, ...] = field(default_factory=tuple)

    def by_name(self, name: str) -> IndexEntry | None:
        """The entry named `name` (or with that PyPI distribution name)."""
        for entry in self.plugins:
            if name in (entry.name, entry.pypi):
                return entry
        return None


def snapshot_path() -> Path:
    """The snapshot shipped in the wheel: cad_for_ai/data/plugin_index.json."""
    return Path(__file__).resolve().parent.parent / "data" / "plugin_index.json"


def refreshed_path() -> Path:
    """Where `cadforai plugin index --refresh` keeps the fetched index: <per-user data dir>/plugin_index.json."""
    from cad_for_ai.core.paths import data_dir

    return data_dir() / "plugin_index.json"


def _problems(data: Any) -> list[str]:
    from cad_for_ai.core import schemas

    return list(schemas.problems(data, index_schema()))


def parse_index(data: Any, origin: str = "") -> PluginIndex:
    """A PluginIndex from index JSON; entries that break plugin-index-1 are left out and listed in `problems`."""
    if not isinstance(data, Mapping):
        return PluginIndex(origin=origin, problems=("the index must be a JSON object",))
    problems = []
    entries = []
    for i, row in enumerate(data.get("plugins") or ()):
        found = _problems({"cadforai": 1, "plugins": [row]})
        if found:
            problems += [f"plugins[{i}]: {p}" for p in found]
            continue
        entries.append(
            IndexEntry(
                name=row["name"],
                pypi=row["pypi"],
                namespace=row["namespace"],
                ops=tuple(row.get("ops") or ()),
                implements=tuple(row.get("implements") or ()),
                kit=str(row.get("kit", "unknown")),
                core=str(row.get("core", "")),
                repo=str(row.get("repo", "")),
                domains=tuple(row.get("domains") or ()),
                summary=str(row.get("summary", "")),
            )
        )
    if data.get("cadforai") != 1:
        problems.append('"cadforai" must be 1')
    return PluginIndex(tuple(entries), origin, str(data.get("updated", "")), tuple(problems))


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def load_index(path: str | Path | None = None) -> PluginIndex:
    """The index to use: `path`, else CADFORAI_PLUGIN_INDEX, else the refreshed copy, else the shipped snapshot
    (an unreadable file falls through to the next source; nothing at all gives an empty index)."""
    candidates: list[tuple[Path, str]] = []
    if path is not None:
        candidates.append((Path(path), str(path)))
    env = os.environ.get(INDEX_ENV, "").strip()
    if env:
        candidates.append((Path(env), "env"))
    try:
        candidates.append((refreshed_path(), "refreshed"))
    except Exception:  # noqa: BLE001 - no per-user directory (unusual sandboxes): use the snapshot
        candidates = list(candidates)
    candidates.append((snapshot_path(), "snapshot"))
    for candidate, origin in candidates:
        data = _read(candidate)
        if data is not None:
            return parse_index(data, origin)
    return PluginIndex(origin="none")


def providers(name: str, index: PluginIndex | None = None) -> list[IndexEntry]:
    """Known plugins that implement interface `name`, kit status pass first."""
    idx = index if index is not None else load_index()
    found = [e for e in idx.plugins if name in e.implements]
    order = {status: i for i, status in enumerate(KIT_STATUSES)}
    return sorted(found, key=lambda e: (order.get(e.kit, 9), e.name))


def install_hints(name: str, index: PluginIndex | None = None) -> list[str]:
    """`pip install <dist> (kit <status>, core <version>)` for every known provider of `name`."""
    return [e.hint() for e in providers(name, index)]


def not_implemented_fix(name: str, index: PluginIndex | None = None) -> str:
    """The fix of E_NOT_IMPLEMENTED for reserved contract `name` as section 7.4 describes it: the exact scaffold
    command, then the known providers with their kit status and install command. The core builds its own fix
    from the shipped snapshot only ("pip install <dist> (<kit>)"); core issue impl-plugins/CI-1 asks it to use
    this function or `install_hints`, which read the refreshed index and CADFORAI_PLUGIN_INDEX too."""
    fix = f"cadforai plugin new x.<you> --implements {name}"
    hints = install_hints(name, index)
    if hints:
        fix += "; known providers: " + "; ".join(hints[:3])
    return fix


def search(words: str | Sequence[str], index: PluginIndex | None = None) -> list[IndexEntry]:
    """Entries whose name, ops, implements, domains or summary contain every word (case-insensitive)."""
    idx = index if index is not None else load_index()
    terms = [w.lower() for w in (words.split() if isinstance(words, str) else words) if w.strip()]
    out = []
    for entry in idx.plugins:
        text = " ".join([entry.name, entry.pypi, *entry.ops, *entry.implements, *entry.domains, entry.summary]).lower()
        if all(t in text for t in terms):
            out.append(entry)
    return out


def refresh(source: str | Path | None = None, *, timeout_s: float = 20.0) -> tuple[Path, PluginIndex]:
    """Fetch the index from `source` (a URL, a file path or file:// URL; default CADFORAI_PLUGIN_INDEX_URL or
    DEFAULT_SOURCE), validate it and store it as the refreshed copy. Only on request (`plugin index --refresh`).
    Raises CadError E_SCHEMA_INVALID for an invalid index and E_MODEL_LOAD when it cannot be fetched."""
    from cad_for_ai.core.errors import CadError

    src = str(source or os.environ.get(SOURCE_ENV, "") or DEFAULT_SOURCE)
    try:
        if src.startswith(("http://", "https://")):
            import urllib.request

            req = urllib.request.Request(src, headers={"User-Agent": "cadforai-plugin-index"})
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                text = resp.read().decode("utf-8-sig")
        else:
            local = Path(src.removeprefix("file://"))
            text = local.read_text(encoding="utf-8-sig")
    except OSError as exc:
        shown = src if src.startswith(("http://", "https://")) else Path(src.removeprefix("file://")).as_posix()
        why = getattr(exc, "strerror", None) or getattr(exc, "reason", None) or type(exc).__name__
        raise CadError(
            "E_MODEL_LOAD",
            f"cannot fetch the plugin index from {shown}: {why}",
            "check the network or pass --from with a local copy of ecosystem/plugins.json",
        ) from None
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise CadError("E_SCHEMA_INVALID", f"the plugin index is not JSON: {exc}", "fix the index file") from None
    problems = _problems(data)
    if problems:
        raise CadError(
            "E_SCHEMA_INVALID",
            "the plugin index breaks plugin-index-1: " + "; ".join(problems[:5]),
            "fix the listed entries of the index",
        )
    target = refreshed_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, target)
    return target, parse_index(data, "refreshed")

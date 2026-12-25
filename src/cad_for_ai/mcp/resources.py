"""The MCP resources of section 6, as plain functions (no mcp import): cadforai://docs/{topic},
cadforai://ops/{name}, cadforai://errors/{code}, cadforai://ws/out/{path} and cadforai://ws/results/{id}.

Unknown names come back as an error envelope text (with did_you_mean or allowed), so an agent reads a fix instead of
a protocol error. Produced files are read only from the workspace's .cadforai/out/ (no other path is reachable);
text files come back as text, others (PNG) as bytes.
"""

from __future__ import annotations

import difflib
import json
import re
from pathlib import Path
from typing import Any

__all__ = ["DOC_DIRS", "doc_topics", "read_doc", "read_error", "read_op", "read_out", "read_result", "search_docs"]

DOC_DIRS = ("", "concepts", "domains", "recipes", "reference", "plugins", "ops")
_TOPIC_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,80}$")
_OUT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,200}$")
_RID_RE = re.compile(r"^r[:-]([0-9a-f]{8,64})$")


def _error(label: str, code: str, msg: str, fix: str, **extra: Any) -> str:
    from cad_for_ai.cli.format import error_envelope, format_envelope
    from cad_for_ai.core.errors import CadError

    return format_envelope(error_envelope(label, CadError(code, msg, fix, **extra)))


def _doc_roots() -> list[Path]:
    """Where Markdown docs are looked for: the package's data/docs (wheels), then the source tree's docs/."""
    pkg = Path(__file__).resolve().parent.parent
    roots = [pkg / "data" / "docs"]
    repo_docs = pkg.parent.parent / "docs"
    if pkg.parent.name == "src" and (pkg.parent.parent / "pyproject.toml").is_file():
        roots.append(repo_docs)
    return [r for r in roots if r.is_dir() and r.resolve() == r]


def _doc_index() -> dict[str, Path]:
    """Map shipped topics to their public locations, never scanning the checkout."""
    for root in _doc_roots():
        manifest = root / "reference/topics.json"
        if not manifest.is_file() or manifest.resolve() != manifest:
            continue
        topics = {}
        for name, relative in json.loads(manifest.read_text("utf-8")).items():
            folder, _, filename = relative.rpartition("/")
            stem = "index" if name == "overview" else name
            if _TOPIC_RE.fullmatch(name) and folder in DOC_DIRS and filename == f"{stem}.md":
                topics[name] = root / folder / filename
        return topics
    return {}


def _read_topic(path: Path) -> str | None:
    if not path.is_file() or path.resolve() != path:
        return None
    return path.read_text("utf-8")


def doc_topics() -> list[str]:
    """Every topic name: file stems in the doc folders ("agent-interfaces", "quickstart", ...), sorted."""
    return sorted({"index", *_doc_index()})


def read_doc(topic: str) -> str:
    """The Markdown of a docs topic (a file stem of docs/, docs/concepts/, docs/domains/, ...); "index" lists them."""
    topic = (topic or "").strip().lower()
    topic = topic.removesuffix(".md")
    if topic == "index":
        return "Docs topics (read cadforai://docs/<topic>):\n" + "\n".join(t for t in doc_topics() if t != "index")
    path = _doc_index().get(topic)
    if path and (content := _read_topic(path)) is not None:
        return content
    topics = doc_topics()
    return _error(
        f"docs {topic}",
        "E_REF_NOT_FOUND",
        f"no docs topic {topic!r}",
        "read cadforai://docs/index for the topics",
        did_you_mean=difflib.get_close_matches(topic, topics, n=3, cutoff=0.5),
    )


def search_docs(query: str, limit: int = 8) -> list[dict[str, str]]:
    """Match all task words, ranking topic names and headings before incidental mentions."""

    def words(value: str) -> set[str]:
        return set(re.findall(r"[^\W_]+", value.casefold()))

    terms = words(query)
    if not terms:
        return []
    matches = []
    for name, path in _doc_index().items():
        text = _read_topic(path)
        if not text or not terms <= words(name + " " + text):
            continue
        heading = re.search(r"^# (.+)$", text, re.MULTILINE)
        title = heading.group(1).strip() if heading else name
        # A first paragraph after the heading describes what to expect, even when the matched
        # words occur only in a code example or a table far below it.
        intro = text[heading.end() :] if heading else text
        summary = " ".join(intro.strip().split("\n\n", 1)[0].split())
        reserved = path.parent.name == "ops" and "**Reserved interface." in text
        if len(summary) > 200:
            summary = summary[:200].rsplit(" ", 1)[0] + "…"
        score = (
            name == query.strip().casefold(),
            not reserved,
            len(terms & words(name)),
            len(terms & words(title)),
            len(terms & words(summary)),
        )
        category = {"ops": "operation", "recipes": "recipe"}.get(path.parent.name, "guide")
        kind = "reserved" if reserved else category
        matches.append((score, {"topic": name, "kind": kind, "title": title, "summary": summary}))
    matches.sort(key=lambda hit: hit[0], reverse=True)
    return [row for _, row in matches[:limit]]


def read_op(name: str) -> str:
    """The describe text of an op with its JSON Schema (what cad_describe(op, schema=true) returns)."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.serve.session import describe_text

    try:
        return describe_text(name, schema=True, examples=True)
    except CadError as err:
        from cad_for_ai.cli.format import error_envelope, format_envelope

        return format_envelope(error_envelope(name, err))


def read_error(code: str) -> str:
    """{"code", "exit", "fix", "doc", "critical"} of an E_*/W_* code, or {"code", "unit", "doc"} of a finding code."""
    from cad_for_ai.core import errors

    code = (code or "").strip().upper()
    info = errors.code_info(code)
    if info is not None:
        out: dict[str, Any] = {"code": info.code, "exit": info.exit, "fix": info.fix, "doc": info.doc}
        if info.critical:
            out["critical"] = True
            out["marker"] = info.marker
        return json.dumps(out, separators=(",", ":"))
    finding = errors.FINDINGS.get(code)
    if finding is not None:
        return json.dumps({"code": finding.code, "unit": finding.unit, "doc": finding.doc}, separators=(",", ":"))
    known = sorted(errors.CODES) + sorted(errors.FINDINGS)
    return _error(
        f"errors {code}",
        "E_REF_NOT_FOUND",
        f"no error, warning or finding code {code!r}",
        "use a code from an envelope's error, warn or findings",
        did_you_mean=difflib.get_close_matches(code, known, n=3, cutoff=0.6),
    )


def read_out(root: Path, path: str) -> str | bytes:
    """A produced file of the workspace: .cadforai/out/<path> (the name an envelope's files gives, with or without
    the .cadforai/out/ prefix); text files as text, others as bytes."""
    name = (path or "").replace("\\", "/")
    for prefix in (".cadforai/out/", "out/"):
        name = name.removeprefix(prefix)
    if not _OUT_RE.match(name) or ".." in name:
        return _error(
            "ws out",
            "E_PATH_OUTSIDE",
            f"{path!r} is not a produced file name",
            "use a path from an envelope's files (.cadforai/out/<name>)",
        )
    folder = Path(root) / ".cadforai" / "out"
    target = folder / name
    if not target.is_file():
        produced = sorted(p.name for p in folder.glob("*")) if folder.is_dir() else []
        return _error(
            "ws out",
            "E_REF_NOT_FOUND",
            f"no produced file {name}",
            "use a path from an envelope's files",
            did_you_mean=difflib.get_close_matches(name, produced, n=3, cutoff=0.5),
        )
    data = target.read_bytes()
    if b"\x00" not in data[:4096]:
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            pass
    return data


# What the stored file holds for the cache, the checks and the renderer.
_RESULT_BOOKKEEPING = ("key", "deps", "names", "defaulted", "metrics", "size_mm")


def read_result(root: Path, rid: str) -> str:
    """The stored result of r:ID (or r-ID) at full precision, as results/<fs id>.json keeps it (section 4.2): the
    envelope with unrounded data and the coerced params, without the cache bookkeeping and empty fields. Envelopes
    round by key suffix; this is where the computed digits are read."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.render import dumps
    from cad_for_ai.core.workspace import Workspace

    match = _RID_RE.match((rid or "").strip())
    if match is None:
        return _error("ws results", "E_REF_SYNTAX", f"{rid!r} is not a result id", "pass r:<8+ hex digits>")
    try:
        full = Workspace.find(explicit=Path(root)).result(f"r:{match.group(1)}")
    except CadError as err:
        from cad_for_ai.cli.format import error_envelope, format_envelope

        return format_envelope(error_envelope("ws results", err))
    kept = {k: v for k, v in full.items() if k not in _RESULT_BOOKKEEPING and v is not None and v != [] and v != {}}
    return dumps(kept)

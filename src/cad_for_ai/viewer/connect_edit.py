"""Edit just one local MCP entry. Preserve the surrounding UTF-8 bytes and verify the parsed result."""

from __future__ import annotations

import codecs
import json
import re
from collections.abc import Callable
from typing import Any

from cad_for_ai.core.errors import CadError

SERVER = "cad-for-ai"
LIMIT = 1024 * 1024


def invalid() -> CadError:
    return CadError(
        "E_VIEW_INPUT",
        "Cannot safely edit these client settings.",
        "Check the file syntax and server table, or copy the generated settings manually.",
    )


def _unique(pairs: list[tuple[str, Any]]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise invalid()
    return obj


def _nonfinite(_: str) -> None:
    raise invalid()


def _toml_parser() -> Callable[[str], dict]:
    try:
        from tomllib import loads
    except ModuleNotFoundError:
        try:
            from tomli import loads
        except ImportError:
            raise CadError(
                "E_DEP_MISSING",
                "Editing Codex settings needs a TOML parser.",
                "Install the MCP extra or copy the output of cadforai connect setup codex manually.",
            ) from None
    return loads


def parse(raw: bytes, toml: bool) -> dict:
    if len(raw) > LIMIT:
        raise invalid()
    try:
        text = raw.decode("utf-8-sig")
        if not text.strip():
            return {}
        if toml:
            obj = _toml_parser()(text)
        else:
            obj = json.loads(text, object_pairs_hook=_unique, parse_constant=_nonfinite)
    except (ValueError, RecursionError, OverflowError):
        raise invalid() from None
    if not isinstance(obj, dict):
        raise invalid()
    return obj


def entry(raw: bytes, toml: bool) -> dict | None:
    group = parse(raw, toml).get("mcp_servers" if toml else "mcpServers", {})
    if not isinstance(group, dict) or (SERVER in group and not isinstance(group[SERVER], dict)):
        raise invalid()
    return group.get(SERVER)


def _members(text: str, start: int) -> dict[str, tuple[int, int, int]]:
    """Key, value start and value end offsets within one already-validated JSON object."""
    decode = json.JSONDecoder().raw_decode
    cursor = start + 1
    positions = {}
    while True:
        while text[cursor].isspace():
            cursor += 1
        if text[cursor] == "}":
            return positions
        key, key_end = decode(text, cursor)
        value = text.index(":", key_end) + 1
        while text[value].isspace():
            value += 1
        _, end = decode(text, value)
        positions[key] = (cursor, value, end)
        cursor = end
        while text[cursor].isspace():
            cursor += 1
        if text[cursor] == "}":
            return positions
        cursor += 1


def _json(text: str, replacement: dict | None, newline: str) -> str:
    if not text.strip():
        text += "{}"
    base = text.index("{")
    items = _members(text, base)
    key = "mcpServers"
    if key in items:
        base = items[key][1]
        items = _members(text, base)
        key = SERVER
    elif replacement is not None:
        replacement = {SERVER: replacement}
    multiline = "\n" in text
    match = re.search(r'\n([ \t]+)"', text)
    step = match[1] if match else "  "
    indent = text[text.rfind("\n", 0, base) + 1 : base]
    indent = indent[: len(indent) - len(indent.lstrip())]
    pad = indent + step
    if items:
        first = next(iter(items.values()))[0]
        if "\n" in text[base:first]:
            pad = text[text.rfind("\n", base, first) + 1 : first]
    if replacement is None:
        if key not in items:
            return text
        keys = list(items)
        pos = keys.index(key)
        begin, _, end = items[key]
        if pos:
            begin = items[keys[pos - 1]][2]
        elif len(items) > 1:
            end = items[keys[1]][0]
        return text[:begin] + text[end:]
    value = json.dumps(replacement, indent=step if multiline else None, ensure_ascii=False, allow_nan=False)
    value = value.replace("\n", newline + pad)
    if key in items:
        _, begin, end = items[key]
        return text[:begin] + value + text[end:]
    new_member = json.dumps(key) + ": " + value
    if items:
        insert = next(reversed(items.values()))[2]
        return text[:insert] + "," + (newline + pad if multiline else " ") + new_member + text[insert:]
    separator = newline + pad if multiline else ""
    close = newline + indent if multiline and text[base + 1] == "}" else ""
    return text[: base + 1] + separator + new_member + close + text[base + 1 :]


def _toml_value(value: Any) -> str:
    if isinstance(value, str) and "'" not in value and value.isprintable():
        return "'" + value + "'"
    if isinstance(value, (str, bool, int, float)):
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{json.dumps(k)} = {_toml_value(v)}" for k, v in value.items()) + " }"
    raise invalid()


def toml_block(replacement: dict, newline: str) -> str:
    def fields(mapping: dict):
        for key, value in mapping.items():
            token = key if re.fullmatch(r"[a-zA-Z0-9_-]+", key) else json.dumps(key, ensure_ascii=False)
            yield f"{token} = {_toml_value(value)}"

    name = "mcp_servers." + SERVER
    values = replacement.copy()
    env = values.pop("env", None)
    lines = [f"[{name}]", *fields(values)]
    if isinstance(env, dict):
        lines.extend(["", f"[{name}.env]", *fields(env)])
    elif env is not None:
        raise invalid()
    return newline.join(lines)


def _toml(text: str, replacement: dict | None, newline: str, previous: dict | None) -> str:
    block = toml_block(replacement, newline) if replacement is not None else ""
    if previous is None:
        if not block:
            return text
        pad = newline if text and not text.endswith("\n") else ""
        return text + pad + block + (newline if not text or text.endswith("\n") else "")
    loads = _toml_parser()

    # Only replace complete table sections. A bracket inside a multiline value is not a
    # table header: the preceding prefix would fail to parse as a standalone document.
    ranges: list[tuple[int, int]] = []
    start = None
    for line in re.finditer(r"(?m)^[ \t]*\[[^\n]*", text):
        if start is None and "mcp_servers" not in line[0]:
            continue
        try:
            header = loads(line[0].rstrip("\r"))
            loads(text[: line.start()])
        except ValueError:
            continue
        if start is not None:
            ranges.append((start, line.start()))
            start = None
        if SERVER in header.get("mcp_servers", {}):
            start = line.start()
    if start is not None:
        ranges.append((start, len(text)))
    if not ranges:
        raise invalid()
    # Treat a generated entry and its env section as a single unit. Otherwise
    # the blank line inside the block survives every edit as user whitespace.
    # Only match a real table header found above, never a multiline string.
    begin = ranges[0][0]
    try:
        generated = toml_block(previous, newline)
    except (CadError, TypeError, ValueError, RecursionError):
        # A manually created table can have valid TOML types our writer never emits.
        generated = ""
    if generated and text.startswith(generated, begin):
        end = begin + len(generated)
        if end == len(text):
            # For a file without a final newline, insertion added one before the table.
            if not block and text[:begin].endswith(newline):
                begin -= len(newline)
            return text[:begin] + block
        if text.startswith(newline, end):
            return text[:begin] + (block + newline if block else "") + text[end + len(newline) :]

    for begin, end in reversed(ranges):
        # Keep comments and spacing leading into the following application settings.
        lines = text[begin:end].splitlines(keepends=True)
        while lines and (not lines[-1].strip() or lines[-1].lstrip().startswith("#")):
            end -= len(lines.pop())
        new = block if begin == ranges[0][0] else ""
        if new and text[:end].endswith("\n"):
            new += newline
        text = text[:begin] + new + text[end:]
    return text


def edit(raw: bytes, toml: bool, replacement: dict | None) -> bytes:
    expected = parse(raw, toml)
    group = "mcp_servers" if toml else "mcpServers"
    previous = entry(raw, toml)
    if replacement == previous:
        return raw
    if replacement is None:
        del expected[group][SERVER]
    else:
        expected.setdefault(group, {})[SERVER] = replacement
    text = raw.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in text else "\n"
    try:
        changed = _toml(text, replacement, newline, previous) if toml else _json(text, replacement, newline)
        result = (codecs.BOM_UTF8 if raw.startswith(codecs.BOM_UTF8) else b"") + changed.encode()
        actual = parse(result, toml)
    except (ValueError, TypeError, RecursionError):
        raise invalid() from None
    if toml and replacement is None and group not in actual and not expected[group]:
        del expected[group]
    if actual != expected:
        raise invalid()
    return result

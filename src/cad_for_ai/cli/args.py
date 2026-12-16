"""Argument parsing shared by the op form, `call` and other commands (section 5.1).

Values: k=v is parsed as JSON when it parses (12, [1,2,3], true, {"a":1}), otherwise kept as a string (quantities
like "0.25 in", refs, selectors). `--json -` reads all params from stdin: the documented way around PowerShell and
cmd quoting (UTF-8, UTF-8 with BOM and UTF-16 with BOM are read). Call flags: --json FILE|-  --detail
summary|normal|full  --fields a,b  --since r:ID  --budget TOKENS  --format json|text  --save NAME  --feature ID
--no-cache  --timeout S  --parallel  --job  --crosscheck  --ws DIR  --plugin PATH.

Parameters from --json come first, k=v words override them, --save and --feature set save_as and feature. Call
option names given among the parameters (detail, fields, since, budget_tokens, cache, timeout_s, parallel, job,
crosscheck, workspace) are moved to the options, as in cad.call; explicit flags win. Every option value is checked
(a malformed one is E_PARAM_TYPE / E_PARAM_RANGE with exit 2); detail and the token budget default to the
workspace's settings.detail and settings.budget_tokens.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from cad_for_ai.core.execute import CallOptions

__all__ = [
    "OPTION_PARAMS",
    "ArgumentParser",
    "UsageError",
    "add_call_flags",
    "add_common_flags",
    "call_options",
    "call_params",
    "default_detail",
    "parse_kv",
    "read_json_params",
]

# CallOptions fields that may arrive among the parameters (reserved names, so no op declares them).
OPTION_PARAMS = (
    "detail",
    "fields",
    "since",
    "budget_tokens",
    "cache",
    "timeout_s",
    "parallel",
    "job",
    "crosscheck",
    "workspace",
)
_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*(?:@[0-9]+)?(?:\.[A-Za-z_][A-Za-z0-9_]*)?$")
_DETAILS = ("summary", "normal", "full")
_TRUE = ("true", "yes", "on", "1")  # boolean call options given among the params
_FALSE = ("false", "no", "off", "0")


class UsageError(Exception):
    """A command-line usage problem: reported as an E_PARAM_TYPE / E_PARAM_UNKNOWN envelope with exit 2."""

    def __init__(
        self,
        msg: str,
        *,
        code: str = "E_PARAM_TYPE",
        fix: str | None = None,
        param: str | None = None,
        did_you_mean: Sequence[str] = (),
    ) -> None:
        super().__init__(msg)
        self.code = code
        self.msg = msg
        self.fix = fix
        self.param = param
        self.did_you_mean = tuple(did_you_mean)

    def to_error(self) -> Any:
        from cad_for_ai.core.errors import CadError

        return CadError(
            self.code,
            self.msg,
            self.fix or "run cadforai <command> --help",
            param=self.param,
            did_you_mean=self.did_you_mean,
        )


class ArgumentParser(argparse.ArgumentParser):
    """argparse that raises UsageError instead of printing to stderr and exiting, so every usage problem becomes
    one JSON error line on stdout."""

    def error(self, message: str) -> NoReturn:
        code = "E_PARAM_UNKNOWN" if "unrecognized arguments" in message else "E_PARAM_TYPE"
        raise UsageError(f"{self.prog}: {message}", code=code, fix=f"run {self.prog} --help")

    def print_help(self, file: Any = None) -> None:
        """Help goes to the protected stdout (descriptor 1 points at stderr while the CLI runs)."""
        if file is not None:
            super().print_help(file)
            return
        from cad_for_ai.cli.format import write_line

        write_line(self.format_help().rstrip("\n"))

    def print_usage(self, file: Any = None) -> None:
        if file is not None:
            super().print_usage(file)
            return
        from cad_for_ai.cli.format import write_line

        write_line(self.format_usage().rstrip("\n"))


def _reject_constant(text: str) -> Any:
    raise ValueError(f"non-standard JSON constant {text}")


def _value(raw: str) -> Any:
    text = raw.strip()
    if not text:
        return raw
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except ValueError:
        return raw


def parse_kv(items: Sequence[str]) -> dict[str, Any]:
    """Parse "k=v" words: JSON values when they parse, else strings; a word without "=" is a usage error (exit 2)."""
    from cad_for_ai.core.errors import CadError

    out: dict[str, Any] = {}
    for word in items:
        key, sep, raw = str(word).partition("=")
        key = key.strip()
        if not sep or not key:
            raise CadError(
                "E_PARAM_TYPE",
                f"expected name=value, got {word!r}",
                "write parameters as name=value (quote a value with spaces), or pass --json -",
                param=key or None,
            )
        if not _KEY_RE.match(key):
            raise CadError(
                "E_PARAM_TYPE",
                f"{key!r} is not a parameter name",
                "parameter names are letters, digits and _ (OP.name for one op of a multi-call)",
                param=key,
            )
        out[key] = _value(raw)
    return out


def _decode(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if len(data) >= 4 and data[1:2] == b"\x00" and data[3:4] == b"\x00":
        return data.decode("utf-16-le")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def read_json_params(src: str) -> dict[str, Any]:
    """The params object of --json FILE, or of stdin when src is "-" (UTF-8; a UTF-8 or UTF-16 BOM is honoured)."""
    from cad_for_ai.core.errors import CadError

    try:
        if src == "-":
            stream = getattr(sys.stdin, "buffer", None)
            data = stream.read() if stream is not None else (sys.stdin.read() if sys.stdin else "").encode("utf-8")
        else:
            data = Path(src).read_bytes()
    except OSError as exc:
        raise CadError(
            "E_PARAM_TYPE", f"cannot read --json {src}: {exc.strerror or exc}", "pass a JSON file or -", param="--json"
        ) from None
    text = _decode(data).strip()
    if not text:
        return {}
    try:
        obj = json.loads(text)
    except ValueError as exc:
        detail = f"{exc.msg} at line {exc.lineno} column {exc.colno}" if isinstance(exc, json.JSONDecodeError) else exc
        raise CadError(
            "E_PARAM_TYPE",
            f"--json {'stdin' if src == '-' else src} is not valid JSON: {detail}",
            "pass one JSON object of parameters",
            param="--json",
        ) from None
    if not isinstance(obj, dict):
        raise CadError(
            "E_PARAM_TYPE",
            f"--json must hold a JSON object of parameters, got {type(obj).__name__}",
            'pass {"name": value, ...}',
            param="--json",
        )
    return obj


def add_common_flags(p: argparse.ArgumentParser) -> None:
    """--ws DIR and --plugin PATH (repeatable): every command that touches the registry or the workspace."""
    p.add_argument("--ws", metavar="DIR", help="workspace directory (else CADFORAI_WORKSPACE or discovery)")
    p.add_argument("--plugin", metavar="PATH", action="append", default=[], help="load a plugin file or directory")


def add_call_flags(p: argparse.ArgumentParser) -> None:
    """Add the call flags listed above to a parser."""
    p.add_argument("--json", metavar="FILE", help="read the params object from FILE, or from stdin with -")
    p.add_argument("--detail", choices=("summary", "normal", "full"), help="envelope detail (default normal)")
    p.add_argument("--fields", metavar="A,B", help="select paths such as com_mm.2 or checks.rows.0.value")
    p.add_argument("--since", metavar="R:ID", help="return only what changed since an earlier result")
    p.add_argument("--budget", metavar="TOKENS", type=int, help="token budget of the envelope (default 600)")
    p.add_argument("--format", choices=("json", "text"), default="json", help="output format")
    p.add_argument("--save", metavar="NAME", help="workspace name of the produced model (save_as)")
    p.add_argument("--feature", metavar="ID", help="feature id of the produced names")
    p.add_argument("--no-cache", action="store_true", help="run fresh, never from the cache")
    p.add_argument("--timeout", metavar="S", type=float, help="timeout in seconds")
    p.add_argument("--parallel", action="store_true", help="run in a pool worker (several ops: concurrently)")
    p.add_argument("--job", action="store_true", help="run detached as a job and print its id")
    p.add_argument("--crosscheck", action="store_true", help="also run the second kernel and compare")
    add_common_flags(p)


def _settings(ws: Any = None) -> Any:
    """The effective settings of the workspace of --ws (or discovery), or None when they cannot be read (an invalid
    cadforai.json is then reported by the call itself)."""
    try:
        from cad_for_ai.cli import workspace_root
        from cad_for_ai.core.config import load_settings

        return load_settings(workspace_root(str(ws) if ws else None))
    except Exception:  # noqa: BLE001 - incl. NotImplementedError and E_SCHEMA_INVALID: the package defaults apply
        return None


def default_detail(settings: Any = None) -> str:
    """settings.detail (CADFORAI_DETAIL), else "normal"."""
    if settings is None:
        settings = _settings()
    detail = str(getattr(settings, "detail", None) or os.environ.get("CADFORAI_DETAIL", "normal"))
    return detail if detail in _DETAILS else "normal"


def _usage(name: str, value: Any, expected: str, *, code: str = "E_PARAM_TYPE", allowed: Any = None) -> Exception:
    from cad_for_ai.core.errors import CadError

    return CadError(
        code,
        f"{name} must be {expected}, not {value!r}"[:200],
        f"pass {name} as {expected}" if allowed is None else f"pass {name} as one of allowed",
        param=name,
        allowed=allowed,
    )


def _flag(name: str, value: Any) -> bool:
    """A boolean call option given among the params: true/false (also 1/0, yes/no, on/off)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.strip().lower() in _TRUE + _FALSE:
        return value.strip().lower() in _TRUE
    raise _usage(name, value, "true or false", allowed=[True, False])


def _number(name: str, value: Any, *, integer: bool = False, minimum: float = 0.0, inclusive: bool = False) -> Any:
    """A numeric call option: a number (an integer for budget_tokens) above `minimum`."""
    if isinstance(value, str):
        try:
            value = json.loads(value.strip())
        except ValueError:
            pass
    ok_type = isinstance(value, (int, float)) and not isinstance(value, bool)
    if integer and ok_type and isinstance(value, float) and value.is_integer():
        value = int(value)
    if not ok_type or (integer and not isinstance(value, int)):
        raise _usage(name, value, "a whole number" if integer else "a number")
    if not math.isfinite(value) or value < minimum or (value == minimum and not inclusive):
        bound = f">= {minimum:g}" if inclusive else f"> {minimum:g}"
        raise _usage(name, value, f"a number {bound}", code="E_PARAM_RANGE", allowed=[minimum, None])
    return value


def call_options(args: argparse.Namespace, params: dict[str, Any] | None = None) -> CallOptions:
    """The CallOptions of parsed call flags (--save and --feature become the save_as and feature params). Call
    option names found in `params` are moved into the options (explicit flags win). Every value is checked: a
    malformed one is a usage error (E_PARAM_TYPE / E_PARAM_RANGE naming it, exit 2). detail and budget_tokens
    default to settings.detail and settings.budget_tokens of the call's workspace."""
    from cad_for_ai.core.execute import CallOptions

    moved = {k: params.pop(k) for k in OPTION_PARAMS if params is not None and k in params}
    fields_raw = args.fields if getattr(args, "fields", None) else moved.get("fields")
    if isinstance(fields_raw, str):
        fields = tuple(f.strip() for f in fields_raw.split(",") if f.strip())
    elif isinstance(fields_raw, (list, tuple)) and all(isinstance(f, str) for f in fields_raw):
        fields = tuple(fields_raw)
    elif fields_raw is None:
        fields = ()
    else:
        raise _usage("fields", fields_raw, "a comma-separated list of envelope paths")
    ws = getattr(args, "ws", None) or moved.get("workspace")
    if ws is not None and not isinstance(ws, str):
        raise _usage("workspace", ws, "a directory path")
    since = getattr(args, "since", None) or moved.get("since")
    if since is not None and not isinstance(since, str):
        raise _usage("since", since, "a result id r:<hex>")
    detail = getattr(args, "detail", None) or moved.get("detail")
    if detail is not None and detail not in _DETAILS:
        raise _usage("detail", detail, "summary, normal or full", code="E_PARAM_RANGE", allowed=list(_DETAILS))
    timeout = args.timeout if getattr(args, "timeout", None) is not None else moved.get("timeout_s")
    if timeout is not None:
        timeout = float(_number("timeout_s", timeout))
    budget = args.budget if getattr(args, "budget", None) is not None else moved.get("budget_tokens")
    if budget is not None:
        budget = int(_number("budget_tokens", budget, integer=True, minimum=1, inclusive=True))
    flags = {name: _flag(name, moved[name]) for name in ("cache", "parallel", "job", "crosscheck") if name in moved}
    settings = _settings(ws) if detail is None or budget is None else None
    if budget is None:
        found = getattr(settings, "budget_tokens", None)
        budget = found if isinstance(found, int) and not isinstance(found, bool) and found >= 1 else None
    return CallOptions(
        detail=detail or default_detail(settings),
        fields=fields,
        since=since,
        budget_tokens=budget,
        cache=not getattr(args, "no_cache", False) and flags.get("cache", True),
        timeout_s=timeout,
        parallel=bool(getattr(args, "parallel", False)) or flags.get("parallel", False),
        job=bool(getattr(args, "job", False)) or flags.get("job", False),
        crosscheck=bool(getattr(args, "crosscheck", False)) or flags.get("crosscheck", False),
        workspace=Path(ws) if ws else None,
    )


def call_params(args: argparse.Namespace, words: Sequence[str]) -> dict[str, Any]:
    """The params of a call: --json first, then k=v words, then --save (save_as) and --feature."""
    params: dict[str, Any] = {}
    if getattr(args, "json", None):
        params.update(read_json_params(args.json))
    params.update(parse_kv(words))
    if getattr(args, "save", None):
        params["save_as"] = args.save
    if getattr(args, "feature", None):
        params["feature"] = args.feature
    return params

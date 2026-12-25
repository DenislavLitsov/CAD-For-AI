"""Envelope rendering (section 4.7): the only serialiser for the CLI, Python str(), MCP, jsonl and the daemon.

Compact separators, ensure_ascii, fixed key order, empty keys omitted, rounding by unit suffix (4.2), budgets with the
one token estimator, trust-critical warnings kept at every detail level, `since` deltas, `fields` projections, tables
for three or more homogeneous records, and the text format of `--format text`.

The input is the stored full-precision envelope (results/<fs id>.json): the keys of ENVELOPE_KEYS at full precision
(checks and findings as lists of objects, warnings as {"code", "msg", ...}), plus "metrics" (metric key ->
{"unit", "priority", "volatile", "shape"} from the op's `returns`), "size_mm" (the model size for the 1e-9 x size zero
rule) and "params" (the coerced parameters); the renderer ignores any other key.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from cad_for_ai.core.types import Detail

__all__ = [
    "CHECK_COLS",
    "DEFAULT_BUDGET_TOKENS",
    "ENVELOPE_KEYS",
    "ENVELOPE_VERSION",
    "ERROR_BUDGET_TOKENS",
    "ERROR_KEYS",
    "FINDING_KEYS",
    "LIST_STATS_KEYS",
    "META_KEYS",
    "PAGE_CHARS",
    "PLACE_WARNINGS",
    "SUMMARY_BUDGET_TOKENS",
    "SUMMARY_MAX_CHARS",
    "dumps",
    "estimate_tokens",
    "lookup_path",
    "render",
    "render_dict",
    "render_text",
    "round_value",
    "shortened",
    "stored_envelope",
    "to_table",
]

ENVELOPE_VERSION = 1  # meta.v
# Envelope v1 key order (section 4.7); keys whose value is null, empty or default are omitted.
ENVELOPE_KEYS: tuple[str, ...] = (
    "ok",
    "op",
    "id",
    "summary",
    "verdict",
    "data",
    "checks",
    "findings",
    "models",
    "files",
    "method",
    "accuracy",
    "warn",
    "changed",
    "more",
    "truncated",
    "error",
    "meta",
)
FINDING_KEYS: tuple[str, ...] = (
    "code",
    "sev",
    "at",
    "extent",
    "count",
    "size",
    "value",
    "limit",
    "unit",
    "z_mm",
    "ref",
    "hint",
    "fix",
)
ERROR_KEYS: tuple[str, ...] = ("code", "msg", "fix", "param", "retry", "did_you_mean", "allowed", "candidates", "log")
CHECK_COLS: tuple[str, ...] = ("id", "status", "value", "limit", "margin")
META_KEYS: tuple[str, ...] = ("cached", "v", "converted", "read", "job", "workspace", "ms")
LIST_STATS_KEYS: tuple[str, ...] = ("n", "min", "p05", "p50", "p95", "max")
SUMMARY_MAX_CHARS = 160
DEFAULT_BUDGET_TOKENS = 600  # detail=normal; detail=summary targets <= 60 tokens, error envelopes <= 120
SUMMARY_BUDGET_TOKENS = 60  # detail=summary: failing check rows are dropped (last first) beyond it
ERROR_BUDGET_TOKENS = 120  # error envelopes, candidate rows not counted (sections 4.8 and 9)
PAGE_CHARS = 4000  # detail=full is stored and paged by cadforai show / cad_show
MAX_SIGNIFICANT = 7  # of a value with a unit, and never less than its whole part
LEAST_SIGNIFICANT = 4  # what the step of a unit must leave; also the digits of a value without a unit
STEPLESS_SIGNIFICANT = 6
EXACT_SIGNIFICANT = 12  # of metrics the caller goes on calculating with (Metric.exact)
POSE_DECIMALS = 12  # joint readings in mm or deg: below the 1e-9 that a joint limit tolerates
TRANSFORM_DECIMALS = 9  # of a 4x4 matrix: 1e-6 mm at a distance of a metre, and still a rotation for the next call
POSITION_STEP = 0.01  # `at` and `extent`
LIST_LIMIT = 12
_FINDINGS_SHOWN = (5, 3, 1)
_WARN_NORMAL = 5
_WARN_SHRUNK = 3
# Warnings about the place a call was made from, not about its result. An agent sees each of them once, so they stay in
# an error envelope and take no room from the explanation of the error.
PLACE_WARNINGS = frozenset(
    {"W_FILE_SHADOWED", "W_FOLDER_ASSUMED", "W_FOLDER_CHANGED", "W_FOLDER_RESTRICTED", "W_VIEWER_CLOSED"}
)


def estimate_tokens(text: str) -> int:
    """ceil(len(text.encode("utf-8")) / 3.5): the one token estimator used by every budget (renderer, kit, CI)."""
    return math.ceil(len(text.encode("utf-8")) / 3.5)


# ---------------------------------------------------------------------------------------------------------------
# serialisation


def _float_text(x: float) -> str:
    x = float(x)  # numpy floats subclass float, but their repr is "np.float64(20.1)", which is not JSON
    if not math.isfinite(x):
        return "null"
    if x == 0:
        return "0"
    if x.is_integer() and abs(x) < 1e16:
        return str(int(x))
    text = float.__repr__(x)
    if "e" in text:
        mantissa, exp = text.split("e")
        sign = "-" if exp.startswith("-") else ""
        text = f"{mantissa}e{sign}{exp.lstrip('+-').lstrip('0') or '0'}"
    return text


def dumps(obj: Any) -> str:
    """Compact ASCII JSON with the key order of the mappings given; floats without noise ("1e-9", integral floats
    as integers), NaN and infinities as null."""
    parts: list[str] = []
    _dump(obj, parts)
    return "".join(parts)


def _dump(obj: Any, out: list[str]) -> None:
    if obj is None:
        out.append("null")
    elif obj is True:
        out.append("true")
    elif obj is False:
        out.append("false")
    elif isinstance(obj, int):
        out.append(str(int(obj)))
    elif isinstance(obj, float):
        out.append(_float_text(obj))
    elif isinstance(obj, str):
        out.append(json.dumps(obj, ensure_ascii=True))
    elif isinstance(obj, Mapping):
        out.append("{")
        first = True
        for key, value in obj.items():
            if not first:
                out.append(",")
            first = False
            out.append(json.dumps(str(key), ensure_ascii=True))
            out.append(":")
            _dump(value, out)
        out.append("}")
    elif isinstance(obj, (list, tuple)):
        out.append("[")
        for i, value in enumerate(obj):
            if i:
                out.append(",")
            _dump(value, out)
        out.append("]")
    else:
        tolist = getattr(obj, "tolist", None)
        if callable(tolist):
            _dump(tolist(), out)
        else:
            out.append(json.dumps(str(obj), ensure_ascii=True))


# ---------------------------------------------------------------------------------------------------------------
# rounding (4.2)


def _accuracy_step(key: str, unit: str | None, accuracy: Mapping[str, float] | None, x: float) -> float | None:
    if not accuracy:
        return None
    acc = None
    for name in (key, f"abs_{unit}" if unit else None):
        if name and isinstance(accuracy.get(name), (int, float)) and accuracy[name] > 0:
            acc = float(accuracy[name])
            break
    if acc is None and unit and isinstance(accuracy.get("rel"), (int, float)) and accuracy["rel"] > 0 and x:
        acc = abs(x) * float(accuracy["rel"])
    if acc is None or not math.isfinite(acc) or acc <= 0:
        return None
    return float(10.0 ** (math.floor(math.log10(acc)) - 1))


def _round_to_step(x: float, step: float) -> float:
    exponent = math.log10(step)
    if abs(exponent - round(exponent)) < 1e-9:
        return round(x, -round(exponent))
    return float(f"{round(x / step) * step:.12g}")


def _exponent(x: float) -> int:
    return math.floor(math.log10(abs(x)))


def _significant(x: float, digits: int) -> float:
    """`x` with `digits` digits, and at least its whole part: 24691.0 stays 24691."""
    if x == 0 or not math.isfinite(x):
        return x
    return round(x, max(0, digits - 1 - _exponent(x)))


_LENGTH_POWERS: Mapping[str | None, int] = {None: 1, "mm": 1, "mm2": 2, "mm3": 3, "mm4": 4}
# What is zero for quantities without a length when they are measured on a model: acos of a cosine one rounding error
# below 1 gives 1.2e-6 deg, and solvers leave relative residuals of 1e-8 that differ from computer to computer.
_MODEL_NOISE: Mapping[str | None, float] = {"deg": 1e-5, "ratio": 1e-7, "pct": 1e-5}


def _balance_noise(data: Mapping[str, Any]) -> dict[str, float]:
    """Unit -> what counts as zero in the force and moment vectors of a reply. Loads and reactions balance each other,
    so a millionth of the largest is what the solver left of zero, also where a whole vector is zero."""
    from cad_for_ai.core.units import suffix_of

    largest: dict[str, float] = {}

    def walk(key: str, value: Any) -> None:
        if isinstance(value, Mapping):
            table = set(value) == {"cols", "rows"}
            for k, v in zip(value["cols"], zip(*value["rows"])) if table else value.items():
                walk(str(k), v)
        elif isinstance(value, (list, tuple)) and (unit := suffix_of(key)) in ("n", "nmm"):
            for vector in (value, *(v for v in value if isinstance(v, (list, tuple)))):
                largest[unit] = max(largest.get(unit, 0.0), _largest(vector))

    walk("", data)
    return {unit: 1e-6 * most for unit, most in largest.items()}


def _is_noise(
    x: float, unit: str | None, step: float | None, size_mm: float | None, largest: float, zero: float = 0.0
) -> bool:
    """Whether a value is what the arithmetic left of zero: far below the step of its unit, the largest component of
    its vector or, for a value measured on a model, the size of that model. `zero`: what the reply takes for zero in
    vectors of this unit."""
    if abs(x) < 1e-12 * largest or (step is not None and abs(x) < 1e-9 * step) or (largest and abs(x) < zero):
        return True
    if not size_mm:
        return False
    power = _LENGTH_POWERS.get(unit)
    if power is None:
        return abs(x) < _MODEL_NOISE.get(unit, 0.0)
    floor = 1e-9 * size_mm**power
    return abs(x) < (floor if power == 1 or step is None else min(floor, step / 2))


def _round_float(
    x: float,
    key: str,
    unit: str | None,
    accuracy: Mapping[str, float] | None,
    size_mm: float | None,
    pos: bool,
    largest: float = 0.0,
    zero: float = 0.0,
    plain: int = LEAST_SIGNIFICANT,
) -> float | int | None:
    """`largest`: the largest component of the vector that `x` is part of, which sets the digits of all of them.
    `plain`: the digits of a value without a unit."""
    from cad_for_ai.core.units import step_of

    x = float(x)  # a numpy float stays a Python float through the rounding
    if not math.isfinite(x):
        return None
    step = step_of(unit)
    if x == 0 or _is_noise(x, unit, step, size_mm, largest, zero):
        return 0
    if pos:
        y = _round_to_step(x, POSITION_STEP)
        y = _significant(y, MAX_SIGNIFICANT)
    elif unit is None:
        y = _significant(x, plain)
    elif step is None:
        y = _significant(x, STEPLESS_SIGNIFICANT)
    else:
        step = min(step, 10.0 ** (_exponent(max(abs(x), largest)) - LEAST_SIGNIFICANT + 1))
        acc_step = _accuracy_step(key, unit, accuracy, x)
        if acc_step is not None:
            step = max(step, acc_step)
        y = _round_to_step(x, step)
        y = _significant(y, MAX_SIGNIFICANT)
    return _tidy(y)


def _tidy(y: float) -> float | int:
    if y == 0:
        return 0
    if float(y).is_integer() and abs(y) < 2**53:
        return int(y)
    return y


def _keep_digits(value: Any, decimals: int | None, largest: float = 0.0) -> Any:
    """Numbers that are used again: with `decimals`, else with 12 digits. Noise is 0."""
    if isinstance(value, float):
        x = float(value)
        if not math.isfinite(x):
            return None
        if x == 0 or abs(x) < 1e-12 * largest:
            return 0
        return _tidy(_significant(x, EXACT_SIGNIFICANT) if decimals is None else round(x, decimals))
    if isinstance(value, Mapping):
        return {k: _keep_digits(v, _placement_decimals(str(k)) or decimals) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_keep_digits(v, decimals, largest or _largest(value)) for v in value]
    tolist = getattr(value, "tolist", None)
    return _keep_digits(tolist(), decimals) if callable(tolist) else value


def _placement_decimals(key: str) -> int | None:
    """The decimals of joint readings (pose, at_pose) and of 4x4 matrices (transform, plate_transform), which the agent
    passes to the next call; None for any other key."""
    last = key.rsplit("_", 1)[-1]
    return {"pose": POSE_DECIMALS, "transform": TRANSFORM_DECIMALS}.get(last)


def _largest(values: Sequence[Any]) -> float:
    """The largest component of a vector (2 to 4 numbers) or of a matrix of such rows, 0 for other lists."""
    if not 2 <= len(values) <= 4:
        return 0.0
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
        return max((abs(float(v)) for v in values if math.isfinite(v)), default=0.0)
    rows = [_largest(v) for v in values if isinstance(v, (list, tuple))]
    return max(rows) if len(rows) == len(values) and all(rows) else 0.0


def round_value(
    key: str,
    value: Any,
    *,
    accuracy: Mapping[str, float] | None = None,
    size_mm: float | None = None,
    unit: str | None = None,
    exact: bool = False,
    vector: bool = True,
    largest: float = 0.0,
    zeros: Mapping[str, float] = MappingProxyType({}),
    plain: int = LEAST_SIGNIFICANT,
) -> Any:
    """Round a metric by its key's unit suffix (4.2): to the step of the unit while that leaves four digits, else to
    four digits, and never finer than one decade below the declared accuracy.

    At most 7 significant digits, but whole numbers stay whole; a vector or matrix is rounded by its largest component
    (`vector` False: a list of independent values, one by one); `at` and `extent` to 0.01 mm; noise around zero is 0
    (_is_noise, with `zeros` from _balance_noise); NaN and inf -> None (the caller warns W_NONFINITE); unsuffixed floats
    `plain` significant, the sides of a comparison (lhs, rhs) 7. `unit` is the inherited unit for nested keys without a
    suffix (the stats of a `_mm` list keep mm). Metrics declared `exact` keep 12 digits. So do joint readings (`pose`,
    `..._pose`), which rounding can push out of the range of their joint, and whose keys are names of the user even when
    they end in a unit; 4x4 matrices (`transform`, `..._transform`) keep 9 decimals.
    """
    from cad_for_ai.core.units import suffix_of

    decimals = _placement_decimals(key)
    if decimals is not None:
        return _keep_digits(value, decimals)
    if exact:
        return _keep_digits(value, None)
    if key in ("lhs", "rhs"):  # 237.65 <= 237.6 has failed, not 237.7 <= 237.6
        plain = MAX_SIGNIFICANT
    own = suffix_of(key) if key else None
    eff = own or unit
    pos = key in ("at", "extent")

    def inner(name: str, item: Any, most: float = 0.0) -> Any:
        return round_value(
            name, item, accuracy=accuracy, size_mm=size_mm, unit=eff, largest=most, zeros=zeros, plain=plain
        )

    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return _round_float(value, key, eff, accuracy, size_mm, pos, largest, zeros.get(eff or "", 0.0), plain)
    if isinstance(value, Mapping):
        if set(value) == {"cols", "rows"} and isinstance(value.get("rows"), list):
            cols = list(value["cols"])
            return {"cols": cols, "rows": [[inner(str(c), v) for c, v in zip(cols, row)] for row in value["rows"]]}
        return {k: inner(str(k), v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        most = (largest or _largest(value)) if vector else 0.0
        return [inner(key, v, most) for v in value]
    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        how = {"vector": vector, "largest": largest, "zeros": zeros, "plain": plain}
        return round_value(key, tolist(), accuracy=accuracy, size_mm=size_mm, unit=unit, **how)
    return value


def to_table(rows: Sequence[Mapping[str, Any]]) -> dict[str, list[Any]]:
    """Three or more homogeneous records -> {"cols": [...], "rows": [[...], ...]} (token-economy rule 4)."""
    rows = list(rows)
    if not rows:
        return {"cols": [], "rows": []}
    cols = list(rows[0])
    return {"cols": cols, "rows": [[row.get(c) for c in cols] for row in rows]}


def _tables(value: Any) -> Any:
    """Lists of three or more dicts with the same keys become tables, recursively."""
    if isinstance(value, Mapping):
        if set(value) == {"cols", "rows"}:
            return value
        return {k: _tables(v) for k, v in value.items()}
    if isinstance(value, list):
        items = [_tables(v) for v in value]
        if len(items) >= 3 and all(isinstance(v, Mapping) for v in items):
            keys = list(items[0])
            if keys and all(list(v) == keys for v in items) and set(keys) != {"cols", "rows"}:
                return to_table(items)
        return items
    return value


# ---------------------------------------------------------------------------------------------------------------
# envelope assembly


def _critical(code: str) -> bool:
    from cad_for_ai.core.errors import code_info

    info = code_info(code)
    return bool(info is not None and info.critical)


# A warning an op resolved (Ctx.resolve_warning: the input was not a closed solid, the op closed it) keeps its code
# and says so in its msg; it no longer counts as trust-critical (kept first, listed at detail=summary).
_RESOLVED = " (resolved: "


def _critical_warning(w: Mapping[str, Any]) -> bool:
    return _critical(str(w.get("code", ""))) and _RESOLVED not in str(w.get("msg", ""))


def _metric_meta(full: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    metrics = full.get("metrics") or {}
    meta = metrics.get(key)
    return meta if isinstance(meta, Mapping) else {}


def _data(full: Mapping[str, Any], detail: str) -> tuple[dict[str, Any], list[str]]:
    from cad_for_ai.core.op import NON_UNIT_METRICS

    data = full.get("data") or {}
    accuracy = full.get("accuracy") or {}
    size = full.get("size_mm")
    zeros = _balance_noise(data)
    shown: dict[str, Any] = {}
    hidden: list[str] = []
    for key, value in data.items():
        meta = _metric_meta(full, key)
        if detail != "full" and int(meta.get("priority", 1)) >= 2:
            hidden.append(f"data.{key}")
            continue
        # A bisected crossing can have a very small positive volume. It is the
        # evidence distinguishing penetration from simple tangency.
        if key == "first_overlap_mm3" and str(full.get("op", "")).partition("@")[0] == "asm.sweep":
            shown[key] = value
            continue
        unit = meta.get("unit") if isinstance(meta.get("unit"), str) else None
        unit = unit if unit is not None and unit not in NON_UNIT_METRICS else None
        shown[key] = _tables(
            round_value(
                key,
                value,
                accuracy=accuracy,
                size_mm=size,
                unit=unit,
                exact=bool(meta.get("exact")),
                vector=meta.get("shape") != "list",
                zeros=zeros,
                # the outputs of a recipe have names of the user: without a unit nobody knows what four digits lose
                plain=EXACT_SIGNIFICANT if meta.get("unit") == "ref" else LEAST_SIGNIFICANT,
            )
        )
    return shown, hidden


def _check_row(c: Mapping[str, Any], accuracy: Mapping[str, Any], size: Any) -> list[Any]:
    unit = c.get("unit") or None
    key = c.get("id", "").split(".", 1)[-1]
    # a margin is a difference: what is left of two equal numbers is no margin
    sides = [abs(v) for v in (c.get("value"), c.get("limit")) if isinstance(v, (int, float))]
    return [
        c.get("id"),
        c.get("status"),
        round_value(key, c.get("value"), accuracy=accuracy, size_mm=size, unit=unit),
        round_value(key, c.get("limit"), accuracy=accuracy, size_mm=size, unit=unit),
        _round_margin(key, c.get("margin"), sides, accuracy=accuracy, size_mm=size, unit=unit),
    ]


def _round_margin(key: str, margin: Any, sides: Sequence[float], **how: Any) -> Any:
    """A margin rounded as its value and limit are; 0 when it is only their rounding error."""
    if isinstance(margin, float) and abs(margin) <= 1e-12 * max(sides, default=0.0):
        return 0
    return round_value(key, margin, **how)


def _finding(f: Mapping[str, Any], size: Any, *, exact: bool = False) -> dict[str, Any]:
    from cad_for_ai.core.errors import FINDINGS

    out: dict[str, Any] = {}
    info = FINDINGS.get(str(f.get("code", "")))
    size_unit = info.unit if info is not None and info.unit != "count" else None
    for key in FINDING_KEYS:
        value = f.get(key)
        if value is None or (key == "count" and value == 1):
            continue
        if exact:
            out[key] = value
            continue
        if key in ("at", "extent"):
            value = round_value(key, value, size_mm=size)
        elif key == "size":
            value = round_value("size", value, unit=size_unit)
        elif key in ("value", "limit"):
            value = round_value(key, value, unit=f.get("unit") or None)
        elif key == "z_mm":
            value = round_value("z_mm", value)
        elif key == "fix" and isinstance(value, Mapping):
            value = dict(value)
        out[key] = value
    return out


def _warnings(full: Mapping[str, Any]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    out = []
    for w in full.get("warn") or ():
        code = str(w.get("code", ""))
        msg = str(w.get("msg", ""))
        resolved = w.get("resolved")
        if resolved and _RESOLVED not in msg:
            msg = f"{msg}{_RESOLVED}{resolved})"
        if (code, msg) in seen:
            continue
        seen.add((code, msg))
        out.append({"code": code, "msg": msg})
    return out


def _limit_warnings(warns: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    critical = [w for w in warns if _critical_warning(w)]
    rest = [w for w in warns if not _critical_warning(w)]
    room = max(0, limit - len(critical))
    keep = {id(w) for w in critical} | {id(w) for w in rest[:room]}
    return [w for w in warns if id(w) in keep]


def _meta(full: Mapping[str, Any], detail: str) -> dict[str, Any]:
    meta = full.get("meta") or {}
    out: dict[str, Any] = {}
    for key in META_KEYS:
        value = meta.get(key)
        if key == "v":
            out["v"] = ENVELOPE_VERSION
            continue
        if key == "ms" and detail != "full":
            continue
        if key == "cached" and not value:
            continue
        if value in (None, "", [], {}):
            continue
        if key == "read" and detail != "full" and len(value) > LIST_LIMIT:  # an assembly of many parts
            value = [*value[:LIST_LIMIT], f"+{len(value) - LIST_LIMIT}"]
        out[key] = value
    return out


def _error(full: Mapping[str, Any]) -> dict[str, Any] | None:
    err = full.get("error")
    if not err:
        return None
    out = {}
    for key in ERROR_KEYS:
        value = err.get(key)
        if value in (None, "", [], {}, ()):
            continue
        if key == "candidates" and isinstance(value, list):
            value = to_table(value) if value and isinstance(value[0], Mapping) else value
        out[key] = value
    return out


def _assemble(full: Mapping[str, Any], detail: str, *, exact: bool = False) -> tuple[dict[str, Any], list[str]]:
    """The envelope at `detail` before budgets and projections, plus the paths hidden by priority."""
    env: dict[str, Any] = {"ok": bool(full.get("ok", False)), "op": full.get("op", ""), "id": full.get("id", "")}
    accuracy = full.get("accuracy") or {}
    size = full.get("size_mm")
    if full.get("summary"):
        env["summary"] = full["summary"]
    if full.get("verdict"):
        env["verdict"] = full["verdict"]
    checks = list(full.get("checks") or ())
    warns = _warnings(full)
    hidden: list[str] = []
    if detail == "summary":
        failing = [_check_row(c, accuracy, size) for c in checks if c.get("status") == "fail"]
        if failing:
            env["checks"] = {"cols": list(CHECK_COLS), "rows": failing}
        codes = [w["code"] for w in warns if _critical_warning(w)]
        if codes:
            env["warn"] = list(dict.fromkeys(codes))
        error = _error(full)
        if error:
            env["error"] = error
        if (full.get("meta") or {}).get("cached"):
            env["meta"] = {"cached": True}
        return env, hidden
    if exact:
        data = _tables(full.get("data") or {})
    else:
        data, hidden = _data(full, detail)
    if data:
        env["data"] = data
    if checks:
        env["checks"] = {
            "cols": list(CHECK_COLS),
            "rows": [[c.get(k) for k in CHECK_COLS] if exact else _check_row(c, accuracy, size) for c in checks],
        }
    findings = list(full.get("findings") or ())
    if findings:
        shown = findings if detail == "full" else findings[: _FINDINGS_SHOWN[0]]
        env["findings"] = {"n": len(findings), "top": [_finding(f, size, exact=exact) for f in shown]}
    for key in ("models", "files"):
        value = full.get(key)
        if value:
            env[key] = dict(value)
    if full.get("method"):
        env["method"] = full["method"]
    if accuracy:
        env["accuracy"] = {k: v for k, v in accuracy.items()}
    if warns:
        env["warn"] = warns if detail == "full" else _limit_warnings(warns, _WARN_NORMAL)
    error = _error(full)
    if error:
        env["error"] = error
    env["meta"] = _meta(full, detail)
    return env, hidden


def stored_envelope(full: Mapping[str, Any]) -> dict[str, Any]:
    """Public show response with the usual table shapes and the original measured numbers.

    Full display detail includes more fields but still rounds them. A drill-down
    reads the saved numbers without exposing cache keys, script inputs or internal metadata.
    """
    env, _ = _assemble(full, "full", exact=True)
    return _ordered(env)


def _ordered(env: Mapping[str, Any]) -> dict[str, Any]:
    out = {key: env[key] for key in ENVELOPE_KEYS if key in env and env[key] not in (None, "", [], {})}
    if "ok" in env:
        out["ok"] = env["ok"]
        out = {key: out[key] for key in ENVELOPE_KEYS if key in out}
    return out


def _stats(values: Sequence[float]) -> dict[str, Any]:
    xs = sorted(float(v) for v in values)
    n = len(xs)

    def q(p: float) -> float:
        if n == 1:
            return xs[0]
        pos = p * (n - 1)
        lo = math.floor(pos)
        hi = min(lo + 1, n - 1)
        return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)

    return {"n": n, "min": xs[0], "p05": q(0.05), "p50": q(0.5), "p95": q(0.95), "max": xs[-1]}


def _shrink_lists(env: dict[str, Any], full: Mapping[str, Any]) -> bool:
    """Lists longer than 12 in data become {n, min, p05, p50, p95, max} (numbers) or keep 12 items (others)."""
    data = env.get("data")
    if not isinstance(data, dict):
        return False
    accuracy = full.get("accuracy") or {}
    size = full.get("size_mm")
    truncated = env.setdefault("truncated", {})
    changed = False

    def walk(container: dict[str, Any], prefix: str, unit: str | None) -> None:
        nonlocal changed
        from cad_for_ai.core.units import suffix_of

        for key, value in list(container.items()):
            path = f"{prefix}.{key}"
            eff = suffix_of(key) or unit
            if isinstance(value, list) and len(value) > LIST_LIMIT:
                flat = [v for v in value if isinstance(v, (int, float)) and not isinstance(v, bool)]
                if len(flat) == len(value):
                    container[key] = round_value(key, _stats(flat), accuracy=accuracy, size_mm=size, unit=eff)
                    truncated[path] = [0, len(value)]
                else:
                    container[key] = value[:LIST_LIMIT]
                    truncated[path] = [LIST_LIMIT, len(value)]
                changed = True
            elif isinstance(value, dict) and set(value) == {"cols", "rows"} and len(value["rows"]) > LIST_LIMIT:
                truncated[path] = [LIST_LIMIT, len(value["rows"])]
                container[key] = {"cols": value["cols"], "rows": value["rows"][:LIST_LIMIT]}
                changed = True
            elif isinstance(value, dict):
                walk(value, path, eff)

    walk(data, "data", None)
    if not truncated:
        env.pop("truncated", None)
    return changed


def _shrink_maps(env: dict[str, Any]) -> bool:
    """The models and files maps keep LIST_LIMIT entries ("out" first) when they hold more; `truncated` names them
    with [shown, total] and the full maps stay in results/<fs id>.json (cadforai show r:ID models)."""
    changed = False
    for key in ("models", "files"):
        value = env.get(key)
        if not isinstance(value, dict) or len(value) <= LIST_LIMIT:
            continue
        roles = sorted(value, key=lambda role: role != "out")  # stable: "out" first, then the op's order
        env[key] = {role: value[role] for role in roles[:LIST_LIMIT]}
        env.setdefault("truncated", {})[key] = [LIST_LIMIT, len(value)]
        changed = True
    return changed


def _fits(env: Mapping[str, Any], budget: int) -> bool:
    return estimate_tokens(dumps(_ordered(env))) <= budget


def _shrink_summary(env: dict[str, Any], budget: int) -> dict[str, Any]:
    """detail=summary within its budget: failing check rows go first (they are not among the keys that are never
    dropped: ok, op, id, summary, verdict, error, trust-critical warning codes, meta.cached)."""
    checks = env.get("checks")
    while isinstance(checks, dict) and checks["rows"] and not _fits(env, budget):
        checks["rows"] = checks["rows"][:-1]
        if not checks["rows"]:
            env.pop("checks")
            break
    return env


def _about_place(w: Any) -> bool:
    return (str(w.get("code", "")) if isinstance(w, Mapping) else str(w)) in PLACE_WARNINGS


def _error_tokens(env: Mapping[str, Any]) -> int:
    """The tokens of an error envelope without its candidate rows (the 120-token rule of 4.8 excludes them) and
    without what it says about the folder and files of the call (PLACE_WARNINGS)."""
    probe = dict(env)
    error = env.get("error")
    if isinstance(error, Mapping):
        probe["error"] = {k: v for k, v in error.items() if k != "candidates"}
    probe["warn"] = [w for w in env.get("warn") or () if not _about_place(w)]
    return estimate_tokens(dumps(_ordered(probe)))


def shortened(text: str, limit: int) -> str:
    """The text, or as many whole words of it as `limit` characters hold: half a number would be a wrong one."""
    return text if len(text) <= limit else text[: max(0, limit - 4)].rsplit(" ", 1)[0] + " ..."


def _cut(text: str, keep: int) -> str:
    return text if len(text) <= keep else text[: max(0, keep - 3)].rstrip() + "..."


def _shrink_error(env: dict[str, Any], budget: int) -> dict[str, Any]:
    """Keep an error envelope within `budget` tokens (_error_tokens). code, param, retry, did_you_mean, log,
    candidates and PLACE_WARNINGS are always kept. In this order, until it fits: non-critical warnings go; the per-param
    `allowed` entries of a multi-problem error go, largest first; a fix's trailing "(param, ...)" list goes (msg
    names each param); the problems of a multi-problem msg beyond the first are counted ("+N more"); a long
    `allowed` value list is cut (msg says how many more); then fix and msg are shortened, and `allowed` dropped."""
    error = env.get("error")
    if not isinstance(error, Mapping) or _error_tokens(env) <= budget:
        return env
    error = dict(error)
    env["error"] = error

    def fits() -> bool:
        return _error_tokens(env) <= budget

    warns = env.get("warn")
    if isinstance(warns, list) and warns:
        kept = [
            w
            for w in warns
            if _about_place(w) or (_critical_warning(w) if isinstance(w, Mapping) else _critical(str(w)))
        ]
        if kept:
            env["warn"] = kept
        else:
            env.pop("warn")
    allowed = error.get("allowed")
    if isinstance(allowed, list) and allowed and all(isinstance(a, Mapping) for a in allowed):
        entries = list(allowed)
        while entries and not fits():
            entries.remove(max(entries, key=lambda a: len(dumps(a))))
            error["allowed"] = entries
        if not entries:
            error.pop("allowed", None)
    fix = str(error.get("fix") or "")
    if not fits() and fix.endswith(")") and " (" in fix:
        error["fix"] = fix[: fix.rindex(" (")]
    parts = str(error.get("msg") or "").split("; ")
    shown = len(parts)
    while shown > 1 and not fits():
        shown -= 1
        error["msg"] = "; ".join(parts[:shown]) + f"; +{len(parts) - shown} more"
    allowed = error.get("allowed")
    if isinstance(allowed, list) and len(allowed) > 4 and not all(isinstance(a, Mapping) for a in allowed):
        total = len(allowed)
        base = str(error.get("msg") or "")
        while len(allowed) > 4 and not fits():
            allowed = allowed[:-1]
            error["allowed"] = allowed
            error["msg"] = f"{base} ({total - len(allowed)} more allowed values: cadforai describe)"
    for key, floor in (("fix", 40), ("msg", 30)):
        text = str(error.get(key) or "")
        while len(text) > floor and not fits():
            text = _cut(text, max(floor, len(text) - 12))
            error[key] = text
    if not fits():
        error.pop("allowed", None)
    return env


def _shrink(env: dict[str, Any], full: Mapping[str, Any], budget: int) -> dict[str, Any]:
    if _fits(env, budget):
        return env
    findings = env.get("findings")
    if isinstance(findings, dict):
        for k in _FINDINGS_SHOWN[1:]:
            if len(findings["top"]) > k:
                findings["top"] = findings["top"][:k]
                if _fits(env, budget):
                    return env
    if _shrink_lists(env, full) and _fits(env, budget):
        return env
    if _shrink_maps(env) and _fits(env, budget):
        return env
    data = env.get("data")
    if isinstance(data, dict):
        more = env.setdefault("more", [])
        for priority in (2, 1):
            for key in reversed(list(data)):
                if int(_metric_meta(full, key).get("priority", 1)) == priority:
                    del data[key]
                    more.append(f"data.{key}")
                    if _fits(env, budget):
                        return env
        if not data:
            env.pop("data", None)
            # every metric moved: the one path "data" names them all, so a small budget never lists each of them
            more[:] = ["data"] + [p for p in more if p != "data" and not p.startswith("data.")]
    warns = env.get("warn")
    if isinstance(warns, list):
        env["warn"] = _limit_warnings(warns, _WARN_SHRUNK)
    return env


# ---------------------------------------------------------------------------------------------------------------
# since and fields


def _leaves(value: Any, prefix: str, out: dict[str, Any]) -> None:
    if isinstance(value, Mapping) and set(value) != {"cols", "rows"}:
        for k, v in value.items():
            _leaves(v, f"{prefix}.{k}", out)
    else:
        out[prefix] = value


def _comparable(full: Mapping[str, Any]) -> dict[str, Any]:
    env, _ = _assemble(full, "full")
    leaves: dict[str, Any] = {}
    _leaves(env.get("data", {}), "data", leaves)
    if env.get("verdict") is not None:
        leaves["verdict"] = env.get("verdict")
    for c in full.get("checks") or ():
        leaves[f"checks.{c.get('id')}"] = c.get("status")
    return leaves


def _changed(full: Mapping[str, Any], since: Mapping[str, Any]) -> dict[str, Any]:
    new = _comparable(full)
    old = _comparable(since)
    changed: dict[str, Any] = {}
    for path in list(old) + [p for p in new if p not in old]:
        a, b = old.get(path), new.get(path)
        if a != b:
            changed[path] = [a, b]
    return changed or {"unchanged": True}


def lookup_path(node: Any, path: str) -> tuple[bool, Any]:
    """Read a public envelope path. On failure return the last valid container for diagnostics.

    Both fields and show use zero-based indices. Within a table row a unique column name can
    replace its index. Keep the header only for the two steps from rows to a cell so a nested
    vector or an unrelated list cannot inherit the row's aliases.
    """
    header = columns = None
    for part in path.split(".") if path else ():
        if isinstance(node, Mapping) and part in node:
            header = node.get("cols") if part == "rows" else None
            columns = None
            node = node[part]
        elif isinstance(node, (list, tuple)):
            if part.isascii() and part.isdecimal() and len(part) <= 10:
                index = int(part)
            elif isinstance(columns, (list, tuple)) and columns.count(part) == 1:
                index = columns.index(part)
            else:
                return False, node
            if index >= len(node):
                return False, node
            node = node[index]
            columns, header = header, None
        else:
            return False, node
    return True, node


def _selection(values: Mapping[str, Any]) -> dict[str, Any]:
    """Use literal index keys for partial arrays. A complete parent always keeps its original shape."""
    picked: dict[str, Any] = {}
    for path, value in values.items():
        parts = path.split(".")
        if any(".".join(parts[:end]) in values for end in range(1, len(parts))):
            continue
        node = picked
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value
    return picked


def _project(full: Mapping[str, Any], fields: Sequence[str]) -> dict[str, Any]:
    env, _ = _assemble(full, "full")
    out: dict[str, Any] = {"ok": env["ok"], "op": env["op"], "id": env["id"]}
    selected: dict[str, Any] = {}
    for path in fields:
        path = path.strip()
        if not path:
            continue
        found, value = lookup_path(env, path)
        if not found and not path.startswith(("data.", "meta.")) and path not in ENVELOPE_KEYS:
            path = "data." + path
            found, value = lookup_path(env, path)
        if found:
            selected[path] = value
    picked = _selection(selected)
    for key in ENVELOPE_KEYS:
        if key in picked:
            out[key] = picked[key]
    codes = [w["code"] for w in _warnings(full) if _critical_warning(w)]
    if codes:
        out["warn"] = list(dict.fromkeys(codes))
    error = _error(full)
    if error:
        out["error"] = error
    if (full.get("meta") or {}).get("cached"):
        out["meta"] = {"cached": True}
    return _ordered(out)


# ---------------------------------------------------------------------------------------------------------------
# entry points


def render_dict(
    full: Mapping[str, Any],
    *,
    detail: Detail = "normal",
    budget_tokens: int | None = None,
    fields: Sequence[str] = (),
    since: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The rendered envelope as an ordered dict (what `render` serialises)."""
    meta = dict(full.get("meta") or {})
    folder = meta.pop("workspace", None)
    if folder:  # which folder a reply comes from is shown at every detail and takes no room from the answer
        env = render_dict(
            {**full, "meta": meta}, detail=detail, budget_tokens=budget_tokens, fields=fields, since=since
        )
        env["meta"] = {**env.get("meta", {}), "workspace": folder}
        return _ordered(env)
    if detail not in ("summary", "normal", "full"):
        detail = "normal"
    error_budget = ERROR_BUDGET_TOKENS if budget_tokens is None else min(int(budget_tokens), ERROR_BUDGET_TOKENS)
    if fields:
        return _shrink_error(_project(full, fields), error_budget)
    env, hidden = _assemble(full, detail)
    if since is not None and env.get("ok"):
        env.pop("data", None)
        env.pop("checks", None)
        env["changed"] = _changed(full, since)
        hidden = []
    if hidden:
        env["more"] = list(hidden)
    if detail == "normal":
        budget = DEFAULT_BUDGET_TOKENS if budget_tokens is None else int(budget_tokens)
        env = _shrink(env, full, budget)
    elif detail == "full" and budget_tokens is not None:
        env = _shrink(env, full, int(budget_tokens))
    elif detail == "summary":
        budget = SUMMARY_BUDGET_TOKENS if budget_tokens is None else int(budget_tokens)
        env = _shrink_summary(env, budget)
    if env.get("more") == []:
        env.pop("more")
    if detail != "full":
        env = _shrink_error(env, error_budget)
    return _ordered(env)


def render(
    full: Mapping[str, Any],
    *,
    detail: Detail = "normal",
    budget_tokens: int | None = None,
    fields: Sequence[str] = (),
    since: Mapping[str, Any] | None = None,
) -> str:
    """Render a stored full-precision envelope (results/<fs id>.json) as one compact JSON line.

    summary keeps ok, op, id, summary, verdict, failing check rows, error, trust-critical warning codes and
    meta.cached; normal adds the rest within `budget_tokens` (default 600), shrinking in order: findings 5 -> 3 -> 1,
    lists over 12 -> {n, min, p05, p50, p95, max}, priority 2 then 1 metrics -> `more`, non-critical warnings beyond
    3 dropped. `since` (the earlier full envelope) replaces data and checks by `changed`; `fields` projects paths.
    Error envelopes (summary and normal detail, and projections) stay within 120 tokens, candidate rows, place
    warnings and meta.workspace excluded.
    meta.ms appears only at detail=full. Identical inputs give identical bytes excluding meta and volatile metrics.

    Lists shortened to statistics keep their full values in results/<fs id>.json (`cadforai show r:ID
    data.<key>`), and `truncated` names each shortened path with [shown, total].
    """
    return dumps(render_dict(full, detail=detail, budget_tokens=budget_tokens, fields=fields, since=since))


def _text_value(value: Any) -> str:
    if isinstance(value, str):
        return value
    return dumps(value)


def render_text(full: Mapping[str, Any], *, detail: Detail = "normal") -> str:
    """The --format text form: "PASS check.fdm r:91ab03c4 | <summary>", then "key value" lines per metric,
    "check <id> <status> <value> <limit>", "finding <code> <sev> at x,y,z ref <ref>", "warn <code>" (with its message
    when it is about the folder or files of the call) and "workspace <folder>" when nobody named one."""
    env = render_dict(full, detail=detail)
    if not env.get("ok"):
        head = "ERROR"
    elif env.get("verdict"):
        head = str(env["verdict"]).upper()
    else:
        head = "OK"
    op_name = str(env.get("op", "")).split("@")[0]
    first = f"{head} {op_name} {env.get('id', '')}".rstrip()
    if env.get("summary"):
        first += f" | {env['summary']}"
    elif env.get("error"):
        first += f" | {env['error'].get('code')} {env['error'].get('msg', '')}"
    lines = [first]
    error = env.get("error")
    if error:
        if env.get("summary"):
            lines.append(f"error {error.get('code')} {error.get('msg', '')}")
        if error.get("fix"):
            lines.append(f"fix {error['fix']}")
        for key in ("param", "did_you_mean", "allowed", "retry"):
            if error.get(key):
                lines.append(f"{key} {_text_value(error[key])}")
    for key, value in (env.get("data") or {}).items():
        lines.append(f"{key} {_text_value(value)}")
    for path, change in (env.get("changed") or {}).items():
        lines.append(f"changed {path} {_text_value(change)}")
    checks = env.get("checks")
    if checks:
        for row in checks["rows"]:
            cid, status, value, limit = row[0], row[1], row[2], row[3]
            lines.append(f"check {cid} {status} {_text_value(value)} {_text_value(limit)}")
    findings = env.get("findings")
    if findings:
        for f in findings["top"]:
            line = f"finding {f.get('code')} {f.get('sev')}"
            if f.get("at") is not None:
                line += " at " + ",".join(_text_value(c) for c in f["at"])
            if f.get("ref"):
                line += f" ref {f['ref']}"
            lines.append(line)
    for key in ("models", "files"):
        for role, ref in (env.get(key) or {}).items():
            lines.append(f"{key[:-1]} {role} {ref}")
    warns = env.get("warn") or []
    for w in warns:
        code = w["code"] if isinstance(w, Mapping) else w
        said = f" {w['msg']}" if isinstance(w, Mapping) and code in PLACE_WARNINGS else ""
        lines.append(f"warn {code}{said}")
    if env.get("more"):
        lines.append("more " + " ".join(env["more"]))
    if (env.get("meta") or {}).get("read"):
        lines.append("read " + " ".join(env["meta"]["read"]))
    if (env.get("meta") or {}).get("cached"):
        lines.append("cached true")
    if (env.get("meta") or {}).get("workspace"):
        lines.append(f"workspace {env['meta']['workspace']}")
    text = "\n".join(lines)
    return text.encode("ascii", "replace").decode("ascii")

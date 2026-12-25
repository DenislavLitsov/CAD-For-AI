"""Bounded parser for the common three-axis, units-per-minute NC subset."""

from __future__ import annotations

import math
import re
from pathlib import Path as FilePath

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.kernel.model import atomic_write_bytes
from cad_for_ai.kernel.toolpath import ToolpathModel
from cad_for_ai.lib.cam.motion import Path, metrics

WORD = re.compile(r"([A-Z])\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))")
COMMENT = re.compile(r"\([^()]*\)")


def _bad(n: int, why: str) -> CadError:
    return CadError(
        "E_GCODE_PARSE",
        f"line {n}: {why}",
        "check the motion block or export absolute XYZ linear and XY arc moves",
        param="path",
    )


def _arc(n: int, at: tuple, to: list, command: int, args: dict, unit: float, absolute: bool) -> tuple:
    x, y = at[:2]
    dx, dy = to[0] - x, to[1] - y
    if "R" in args:
        if "I" in args or "J" in args:
            raise _bad(n, "use radius or centre offsets, not both")
        r = args["R"] * unit
        chord = math.hypot(dx, dy)
        if chord < 1e-10 or chord > 2 * abs(r) + 1e-8:
            raise _bad(n, "impossible radius arc")
        s = math.sqrt(max(0.0, r * r - chord**2 / 4)) / chord
        if (command == 2) != (r < 0):
            s = -s
        i, j = dx / 2 - dy * s, dy / 2 + dx * s
    else:
        if not ({"I", "J"} & args.keys()) or (absolute and not {"I", "J"} <= args.keys()):
            raise _bad(n, "arc needs a centre or radius")
        i = args.get("I", 0) * unit - (x if absolute else 0)
        j = args.get("J", 0) * unit - (y if absolute else 0)
    radius = math.hypot(i, j)
    if radius < 1e-9 or abs(math.hypot(dx - i, dy - j) - radius) > max(1e-5, 1e-7 * radius):
        raise _bad(n, "arc radii disagree")
    angle = math.atan2(dy - j, dx - i) - math.atan2(-j, -i)
    turn = 1 if command == 3 else -1
    sweep = turn * ((turn * angle) % math.tau or math.tau)
    return i, j, sweep


def _program(source: str, dialect: str) -> ToolpathModel:
    path = Path()
    unit = 1.0
    feed = 0.0
    mode = None
    absolute = True
    centre_absolute = False
    ended = False
    detected = "generic"
    if dialect == "auto":
        header = source[:2048].lower()
        match = re.search(r"cad_for_ai\s+(grbl|linuxcnc|fanuc)\b", header)
        if match:
            detected = match[1]
        elif re.search(r"(?m)^\s*o\d+", header):
            detected = "fanuc"
        elif "linuxcnc" in header or "grbl" in header:
            detected = "linuxcnc" if "linuxcnc" in header else "grbl"
    else:
        detected = dialect
    speed = 0.0
    running = 0
    programmed_spindle = False
    auxiliary = set()
    preview = "(PREVIEW - " in source[:1024].upper()
    for n, line in enumerate(source.splitlines(), 1):
        if len(line) > 8192:
            raise _bad(n, "block exceeds the length limit")
        line = COMMENT.sub(" ", line).partition(";")[0].strip().upper()
        if not line or line == "%":
            continue
        if ended:
            raise _bad(n, "content follows program end")
        if WORD.sub("", line).strip():
            raise _bad(n, "unknown token or unsupported expression")
        params = {}
        groups = {}
        for letter, text in WORD.findall(line):
            val = float(text)
            if not math.isfinite(val) or abs(val) > 1e8:
                raise _bad(n, "non-finite or excessive value")
            if letter == "G":
                if val in (0, 1, 2, 3, 80):
                    group = "mode"
                elif val in (20, 21):
                    group = "units"
                elif val in (90, 91):
                    group = "distance"
                elif val in (90.1, 91.1):
                    group = "centre"
                elif val in (17, 40, 49, 54, 94):
                    group = text
                else:
                    raise _bad(n, f"unsupported G{text}")
                if group in groups:
                    raise _bad(n, f"duplicate {group} mode")
                groups[group] = val
            elif letter == "M":
                if val in (2, 30):
                    ended = True
                elif val in (3, 4, 5):
                    running = {3.0: 1, 4.0: -1, 5.0: 0}[val]
                    programmed_spindle = True
                elif val in (6, 7, 8, 9):
                    auxiliary.add(f"M{int(val)}")
                else:
                    raise _bad(n, f"unsupported M{text}")
            elif letter in "NO":
                if val != int(val) or val < 0:
                    raise _bad(n, "invalid line or program number")
            elif letter in "XYZIJRFST":
                if letter in params:
                    raise _bad(n, f"duplicate {letter} word")
                params[letter] = val
            else:
                raise _bad(n, f"unsupported {letter} word")
        if "units" in groups:
            unit = 25.4 if groups["units"] == 20 else 1.0
        if "mode" in groups:
            mode = int(groups["mode"])
        if "distance" in groups:
            absolute = groups["distance"] == 90
        if "centre" in groups:
            centre_absolute = groups["centre"] == 90.1
        if "F" in params:
            feed = params["F"] * unit / 60
            if feed <= 0:
                raise _bad(n, "non-positive cutting feed")
        if "T" in params:
            tool = params["T"]
            if int(tool) != tool or not 0 <= tool <= 32767:
                raise _bad(n, "invalid tool number")
            path.tool = int(tool)
        if "S" in params:
            speed = params["S"]
            if speed < 0:
                raise _bad(n, "negative spindle speed")
        path.rpm = speed
        path.spindle = running
        if not params.keys() & set("XYZIJR"):
            continue
        if mode is None or mode == 80:
            raise _bad(n, "missing motion mode")
        if mode != 0 and feed <= 0:
            raise _bad(n, "feed undefined before cutting")
        to = [
            params[k] * unit + (0 if absolute else path.at[i]) if k in params else path.at[i]
            for i, k in enumerate("XYZ")
        ]
        path.run += 1
        if mode in (2, 3):
            i, j, sweep = _arc(n, path.at, to, mode, params, unit, centre_absolute)
            path.go(to, feed, arc=mode, i=i, j=j, sweep=sweep, force=True)
        else:
            if {"I", "J", "R"} & params.keys():
                raise _bad(n, "arc words on linear motion")
            path.go(to, feed if mode else 0, plunge=to[:2] == list(path.at[:2]) and to[2] < path.at[2], force=True)
    return path.finish(
        source="cam.read",
        dialect=detected,
        programmed_spindle=programmed_spindle,
        auxiliary=sorted(auxiliary),
        preview=preview,
    )


def read(ctx: Ctx, path: str, dialect: str) -> Result:
    src = FilePath(ctx.workspace.file_path(path))
    if not src.is_file():
        raise CadError("E_REF_NOT_FOUND", "missing NC file", "supply the path to a CNC program", param="path")
    if src.stat().st_size > 32 * 1024**2:
        raise CadError("E_TOO_LARGE", "program larger than 32 MiB", "split the input program")
    ctx.file_dep(src)
    try:
        text = src.read_text(encoding="utf-8-sig")
    except UnicodeError as err:
        raise _bad(1, "expected an ASCII or UTF-8 NC file") from err
    tp = _program(text, dialect)
    if tp.header["auxiliary"]:
        ctx.warn("W_ESTIMATE", "Auxiliary functions are excluded from motion time. This toolpath cannot be reposted.")
    if tp.header["preview"]:
        ctx.warn("W_ESTIMATE", "Preview program contains assumptions about cutting parameters.")
    return Result(
        models={"out": tp},
        data={**metrics(tp), "dialect": tp.header["dialect"]},
        method="toolpath",
        accuracy={"abs_mm": 1e-6},
    )


def _num(value: float) -> str:
    text = f"{float(value):.7f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _lines(tp: ToolpathModel, controller: str) -> list[str]:
    cols = tp.cols
    start = [float(cols[d + "0_mm"][0]) for d in "xyz"]
    if any(abs(v) > 1e-8 for v in start):
        # A path begins at the origin when it is made or read, so its start is the shift that it got afterwards.
        at = f"({', '.join(map(_num, start))})"
        raise CadError(
            "E_MODEL_INVALID",
            f"the path starts at {at}, not at the work origin",
            f"leave out the shift (translate_mm, about_mm) and set the work origin of the machine at {at} instead, or "
            "move the part before making the path",
        )
    if tp.header.get("auxiliary"):
        raise CadError(
            "E_PARAM_CONFLICT",
            "program includes auxiliary functions outside the postprocessor subset",
            "post the single-tool cutting operation with its original CAM software",
        )
    if len(set(cols["tool"])) > 1:
        raise CadError("E_PARAM_CONFLICT", "multiple tool numbers", "post each single-tool operation separately")
    fanuc = controller == "fanuc"
    lines = ["%", "O1000"] if fanuc else []
    lines.extend(
        [
            f"(CAD_FOR_AI {controller.upper()} - VERIFY STOCK DATUM TOOL FEEDS AND CLEARANCE)",
            "G21 G17 G90 G94",
            "G40 G49 G80",
        ]
    )
    if tp.header.get("preview"):
        lines.append("(PREVIEW - VERIFY CUTTING SETTINGS AND SPINDLE BEFORE USE)")
    if controller == "linuxcnc":
        lines.append("G91.1")
    if cols["tool"][0]:
        lines.append(f"T{int(cols['tool'][0])}")
    last = None
    for k in range(len(tp)):
        spindle = int(cols["spindle"][k]) if "spindle" in cols else 0
        speed = float(cols["spindle_rpm"][k])
        if spindle not in (-1, 0, 1) or (spindle and not speed):
            raise CadError("E_MODEL_INVALID", "invalid programmed spindle state", "review the source program")
        if (spindle, speed) != last:
            if last is not None and last[0] and not spindle:
                lines.append("M5")
            if speed or last is not None:
                lines.append(f"S{_num(speed)}" + ({0: "", 1: " M3", -1: " M4"}[spindle]))
            last = spindle, speed
        mode = int(cols["arc"][k]) if "arc" in cols else 0
        if mode == 0:
            mode = int(cols["kind"][k])
        xyz = [f"{d.upper()}{_num(cols[d + '1_mm'][k])}" for d in "xyz"]
        if mode == 0 and k == 0 and all(abs(cols[d + "1_mm"][k]) < 1e-12 for d in "xy"):
            xyz = xyz[2:]
        fields = [f"G{mode}", *xyz]
        if mode >= 2:
            fields.extend([f"I{_num(cols['i_mm'][k])}", f"J{_num(cols['j_mm'][k])}"])
        if mode != 0:
            f = f"F{_num(60 * cols['feed_mm_s'][k])}"
            if len(" ".join([*fields, f])) > 78:
                lines.append(f)
            else:
                fields.append(f)
        line = " ".join(fields)
        if controller == "grbl" and len(line) > 78:
            raise CadError(
                "E_PARAM_RANGE", "GRBL motion block too long", "move the work origin closer or split the arc"
            )
        lines.append(line)
    if last and last[0]:
        lines.append("M5")
    lines.append("M30" if fanuc else "M2")
    if fanuc:
        lines.append("%")
    return lines


def post(ctx: Ctx, tp: ToolpathModel, controller: str, path: str) -> Result:
    original = metrics(tp)
    if tp.header.get("preview"):
        ctx.warn(
            "W_ESTIMATE", "Preview file. Verify feeds, spindle, origin, tool, workholding and clearance independently."
        )
    dest = ctx.workspace.path_in(path)
    if dest.suffix.lower() not in (".nc", ".ngc", ".cnc", ".tap", ".gcode", ".gco", ".txt"):
        raise CadError(
            "E_PARAM_RANGE",
            "expected a CNC output extension",
            "use a workspace path ending in .nc or .ngc",
            param="path",
        )
    lines = _lines(tp, controller)
    blob = ("\n".join(lines) + "\n").encode("ascii")
    # Verify a byte-for-byte representation before replacing an existing file.
    restored = _program(blob.decode("ascii"), controller)
    a, b = tp.cols, restored.cols
    fail = CadError(
        "E_MODEL_INVALID",
        "postprocessor readback mismatch",
        "check motion continuity, tool, feed and coordinate precision",
    )
    if len(restored) != len(tp) or not np.array_equal(a["kind"], b["kind"]) or not np.array_equal(a["tool"], b["tool"]):
        raise fail
    error = max(
        float(np.max(np.sqrt(sum((a[k + str(side) + "_mm"] - b[k + str(side) + "_mm"]) ** 2 for k in "xyz"))))
        for side in (0, 1)
    )
    use = a["kind"] == 1
    if error > 1e-5 or not np.allclose(a["feed_mm_s"][use], b["feed_mm_s"][use], rtol=0, atol=1e-7):
        raise fail
    if not np.allclose(a["spindle_rpm"], b["spindle_rpm"], rtol=0, atol=1e-6):
        raise fail
    for key in ("arc", "i_mm", "j_mm", "sweep_rad", "spindle"):
        if key in a and not np.allclose(a[key], b[key], atol=1e-5, rtol=0):
            raise fail
    actual = metrics(restored)
    if not math.isclose(original["cut_length_mm"], actual["cut_length_mm"], rel_tol=1e-6, abs_tol=1e-5):
        raise fail
    atomic_write_bytes(dest, blob)
    if dest.read_bytes() != blob:
        raise CadError("E_MODEL_INVALID", "NC file changed after write", "check the workspace and write to a new path")
    data = {
        "lines": len(lines),
        "moves": len(tp),
        "bytes": len(blob),
        "readback_max_error_mm": error,
        "cut_length_mm": actual["cut_length_mm"],
        "time_s": actual["time_s"],
    }
    return Result(files={"out": ctx.workspace.rel(dest)}, data=data, method="toolpath", accuracy={"abs_mm": 1e-6})

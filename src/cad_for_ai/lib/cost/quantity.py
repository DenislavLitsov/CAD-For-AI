"""Manufacturing cost arithmetic with independently replaceable quantity estimates."""

from __future__ import annotations

import itertools
import math
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result


def _profile(ctx: Ctx, ref: str, kind: str, process: str | None = None) -> Any:
    p = ctx.profile(ref)
    if p.kind != kind or (process and p.get("process") != process):
        raise CadError(
            "E_PROFILE_INVALID",
            f"{ref} is not a {process or ''} {kind} profile",
            f"choose a {kind} profile",
            param=kind,
        )
    return p


def _number(p: Any, key: str, *, zero: bool = False) -> float:
    v = p.get(key)
    if type(v) not in (int, float) or not math.isfinite(v) or v < 0 or (not zero and v == 0):
        raise CadError("E_PROFILE_INVALID", f"invalid {key} in {p.ref}", f"provide a valid {key} in the profile")
    return float(v)


def _check(**values: float | None) -> None:
    for key, v in values.items():
        if v is not None and not 0 <= v < math.inf:
            raise CadError("E_PARAM_RANGE", f"invalid {key}", "supply finite, nonnegative amounts", param=key)


def _result(
    ctx: Ctx, data: dict, components: dict[str, float], basis: dict[str, str], *, accuracy: dict | None = None
) -> Result:
    total = sum(components.values())
    if not math.isfinite(total) or not all(math.isfinite(x) for x in data.values() if type(x) in (float, int)):
        raise CadError("E_PARAM_RANGE", "cost exceeds the numeric range", "check units, prices and rates")
    currency = getattr(ctx.settings, "currency", "USD")
    derived = [key for key, source in basis.items() if source != "supplied"]
    if derived:
        ctx.warn(
            "W_ESTIMATE",
            f"Estimated {', '.join(derived)}. See data.basis and replace with measured values for quoting.",
            estimated=derived,
        )
    data.update(
        cost_money=total,
        currency=currency,
        estimated=bool(derived),
        basis={"cols": ["quantity", "source"], "rows": [[key, source] for key, source in basis.items()]},
        **components,
    )
    return Result(
        data=data,
        method="estimate" if derived else "analytic",
        accuracy=accuracy or {},
        verdict="warn" if derived else "pass",
        summary=f"{currency} {total:.8g}" + (" estimated" if derived else " using supplied quantities"),
    )


def _deposited(ctx: Ctx, mesh: Any, profile: Any) -> tuple[float, int, float]:
    """Integrate horizontal sections with dense walls, roofs and floors and a sparse core."""
    import manifold3d as m3d

    layer = _number(profile, "layer_mm")
    first = _number(profile, "first_layer_mm")
    width = _number(profile, "line_width_mm.outer")
    inner = _number(profile, "line_width_mm.inner")
    fraction = _number(profile, "infill.density_ratio", zero=True)
    integers = [profile.get(k) for k in ("walls", "top_layers", "bottom_layers")]
    if fraction > 1 or any(type(n) is not int or n < 0 or n > 100 for n in integers):
        raise CadError(
            "E_PROFILE_INVALID",
            "invalid walls, skin count or infill",
            "use nonnegative counts up to 100 and an infill fraction from zero to one",
        )
    walls, top, bottom = integers
    z0, z1 = [v[2] for v in mesh.bbox()]
    height = z1 - z0
    if height <= 0 or not mesh.volume_mm3() > 0:
        raise CadError("E_MODEL_INVALID", "no positive part volume", "supply a closed part")
    if height > first + 9999 * layer or mesh.tris() > 3_000_000:
        raise CadError(
            "E_TOO_LARGE", "too many layers or triangles for mass estimation", "supply mass_g or simplify the model"
        )
    n = 1 + math.ceil(max(0.0, (height - first) / layer - 1e-10))
    if n * mesh.tris() > 250_000_000 or n * (top + bottom) > 500_000:
        raise CadError("E_TOO_LARGE", "cross-section estimate is too large", "use a slicer and supply mass_g")
    wall = width + (walls - 1) * inner if walls else 0
    levels = [z0] + [z0 + first + i * layer for i in range(n - 1)] + [z1]
    sections = {}
    deposited = 0.0
    for i in range(n):
        if i % 16 == 0:
            ctx.progress(i / n, f"estimating layer {i + 1}/{n}")
        for j in range(i, min(i + top + 1, n)):
            if j not in sections:
                sections[j] = mesh.section((levels[j] + levels[j + 1]) / 2)
        here = sections[i]
        area = here.area()
        if area > 0 and bottom <= i < n - top and fraction < 1:
            dense = here.offset(-wall) if wall else here
            neighbors = [sections[j] for j in range(i - bottom, i + top + 1) if j != i]
            if neighbors:
                dense = m3d.CrossSection.batch_boolean([dense, *neighbors], m3d.OpType.Intersect)
            core = min(area, max(0.0, dense.area()))
            area -= (1 - fraction) * core
        deposited += area * (levels[i + 1] - levels[i])
        sections.pop(i - bottom, None)
    if not deposited > 0:
        raise CadError(
            "E_GEOM_EMPTY",
            "no estimated material across the sampled layers",
            "use a finer layer height or supply mass_g",
        )
    return deposited, n, layer


def fdm_cost(
    ctx: Ctx,
    model: Any,
    printer: str,
    material: str,
    price: float,
    rate: float,
    mass: float | None,
    time: float | None,
    flow: float,
    overhead: float,
    toolpath: Any,
) -> Result:
    _check(price_money_per_kg=price, rate_money_per_h=rate, mass_g=mass, time_h=time, overhead_ratio=overhead)
    if not 0 < flow < math.inf or overhead > 10:
        raise CadError("E_PARAM_RANGE", "invalid time model", "use a positive flow and overhead_ratio from 0 to 10")
    part = ctx.load(model, "mesh")
    machine = _profile(ctx, printer, "printer", "fdm")
    stock = _profile(ctx, material, "material")
    basis = {"mass_g": "supplied", "time_h": "supplied"}
    data = {}
    accuracy = {}
    if toolpath is not None:
        if mass is not None and time is not None:
            raise CadError(
                "E_PARAM_CONFLICT",
                "toolpath has no quantity left to estimate",
                "omit toolpath, mass_g or time_h",
                param="toolpath",
            )
        stats = ctx.call("gcode.stats", toolpath=toolpath).data
        data["layers"] = stats["layers"]
        volume = math.fsum(row[1] for row in stats["features"]["rows"])
        if volume <= 0:
            raise CadError(
                "E_GEOM_EMPTY", "no deposited volume in toolpath", "supply G-code with extrusion", param="toolpath"
            )
        if mass is None:
            density = _number(stock, "density_g_cm3")
            mass = volume * density / 1000
            basis["mass_g"] = "all positive feature volume from G-code times material density, including support"
            data.update(deposited_mm3=volume, density_g_cm3=density)
        if time is None:
            if not stats.get("time_s") or stats["time_s"] <= 0:
                raise CadError("E_GEOM_EMPTY", "no duration available in toolpath", "provide time_h", param="time_h")
            time = stats["time_s"] / 3600
            basis["time_h"] = "slicer time or G-code feed time from gcode.stats"
    elif mass is None or time is None:
        density = _number(stock, "density_g_cm3")
        if mass is None:
            volume, n, h = _deposited(ctx, part, machine)
            mass = volume * density / 1000
            basis["mass_g"] = "mid-layer sections, walls, dense skins and profile infill, excluding supports and waste"
            data.update(layers=n, layer_mm=h)
            accuracy = {"layer_mm": h}
        else:
            volume = mass * 1000 / density
        data.update(deposited_mm3=volume, density_g_cm3=density)
        if time is None:
            time = volume / flow * (1 + overhead) / 3600
            basis["time_h"] = "deposited volume / mean extrusion flow, plus the time overhead"
            data.update(flow_mm3_s=flow, overhead_ratio=overhead)
    data.update(mass_g=mass, time_h=time)
    return _result(
        ctx, data, {"material_money": mass / 1000 * price, "machine_money": time * rate}, basis, accuracy=accuracy
    )


def cnc_cost(
    ctx: Ctx,
    model: Any,
    machine: str,
    rate: float,
    setup: float,
    time: float | None,
    allowance: float,
    feed: float | None,
    cut_width: float,
    cut_depth: float,
    finish: float,
) -> Result:
    _check(rate_money_per_h=rate, setup_money=setup, time_h=time, stock_extra_mm=allowance)
    part = ctx.load(model)
    if part.kind not in ("mesh", "brep"):
        raise CadError("E_KERNEL_MISMATCH", "CNC estimate needs a solid", "provide a solid mesh or B-rep")
    profile = _profile(ctx, machine, "machine")
    basis = {"time_h": "supplied"}
    data = {}
    if time is None:
        if profile.get("process") != "mill":
            raise CadError(
                "E_PROFILE_INVALID", "the time estimate uses a milling machine", "supply time_h or a mill profile"
            )
        maximum = _number(profile, "feed_mm_s")
        feed = maximum * 0.25 if feed is None else feed
        if not 0 < feed <= maximum:
            raise CadError(
                "E_PARAM_RANGE",
                "invalid estimating feed",
                "choose feed_mm_s within the machine limit",
                param="feed_mm_s",
            )
        geometry = ctx.call("measure.summary", model=part).data
        if not geometry.get("valid") or not geometry.get("volume_mm3"):
            raise CadError("E_MODEL_INVALID", "no solid volume", "check and repair the part before estimating")
        stock = math.prod(x + 2 * allowance for x in geometry["size_mm"])
        removed = max(0.0, stock - geometry["volume_mm3"])
        rough = removed / (cut_width * cut_depth)
        final = geometry["area_mm2"] / finish
        time = (rough + final) / feed / 3600
        data.update(
            stock_mm3=stock,
            removed_mm3=removed,
            rough_path_mm=rough,
            finish_path_mm=final,
            feed_mm_s=feed,
            stock_extra_mm=allowance,
            cut_width_mm=cut_width,
            cut_depth_mm=cut_depth,
            finish_step_mm=finish,
        )
        basis["time_h"] = (
            "bounding stock roughing plus full-surface finishing at the estimating feed. Excludes rapids, tool changes and stops"
        )
    data["time_h"] = time
    return _result(ctx, data, {"setup_money": setup, "machine_money": time * rate}, basis)


def _length(e: dict) -> float:
    if e["type"] == "line":
        return math.dist(e["p0"], e["p1"])
    if e["type"] == "circle":
        return math.tau * e["r"]
    if e["type"] == "arc":
        return math.radians((e["a1_deg"] - e["a0_deg"]) % 360 or 360) * e["r"]
    if e["type"] in ("polyline", "spline"):
        pts = e["pts"]
        return sum(math.dist(a, b) for a, b in itertools.pairwise(pts)) + (
            math.dist(pts[0], pts[-1]) if e.get("closed") else 0.0
        )
    raise CadError("E_GEOM_OP_FAILED", "unrecognized cutting edge", "supply the measured cut_length_m")


def sheet_cost(
    ctx: Ctx, model: Any, sheet: str, price: float, rate: float, mass: float | None, length: float | None
) -> Result:
    _check(price_money_per_kg=price, cut_money_per_m=rate, mass_g=mass, cut_length_m=length)
    part = ctx.load(model, "brep")
    profile = _profile(ctx, sheet, "sheet")
    thickness = _number(profile, "thickness_mm")
    basis = {"mass_g": "supplied", "cut_length_m": "supplied"}
    data = {}
    if part.sheet is None and (mass is None or length is None):
        part = ctx.call("sheet.from_solid", model=part, sheet=sheet).models["out"]
    if part.sheet is not None and not math.isclose(part.sheet.thickness_mm, thickness, abs_tol=1e-6):
        raise CadError(
            "E_PARAM_CONFLICT",
            f"part is {part.sheet.thickness_mm:g} mm but sheet is {thickness:g} mm",
            "choose a sheet profile matching the part",
            param="sheet",
        )
    if mass is None or length is None:
        blank = ctx.call("sheet.unfold", model=part)
        area = blank.data["area_mm2"]
        data.update(blank_area_mm2=area, thickness_mm=thickness)
        if mass is None:
            material = _profile(ctx, profile["material"], "material")
            density = _number(material, "density_g_cm3")
            mass = area * thickness * density / 1000
            data["density_g_cm3"] = density
            basis["mass_g"] = "net unfolded area times sheet thickness and density. Excludes drop and scrap"
        if length is None:
            length = math.fsum(_length(e) for e in blank.models["out"].layers["CUT"]) / 1000
            basis["cut_length_m"] = "unfolded inner and outer cutting contours. Excludes lead-ins, kerf and piercing"
    data.update(mass_g=mass, cut_length_m=length)
    return _result(ctx, data, {"material_money": mass / 1000 * price, "cutting_money": length * rate}, basis)

"""Independent linear tolerance chains. The process mean is the midpoint of each tolerance zone."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError


@dataclass(frozen=True)
class Link:
    name: str
    nominal: float
    center: float
    half: float
    uniform: bool

    def std(self, sigma: float) -> float:
        return self.half / (math.sqrt(3) if self.uniform else sigma)


def measured_chain(ctx: Ctx, model: str, intents: list[str]) -> tuple[list[dict], str | None]:
    """The links, resolved on this model revision, including in-memory models, and a remark on those that older versions
    stored with faces of another part: these are measured on that part as it is now."""
    part = ctx.load(model)
    by_id = {i.id: i for i in part.intents if i.kind == "dimension"}
    # Pin every measurement to the loaded geometry. The object store also supports inline
    # models and does not create names or change any existing workspace version.
    ref = f"stackup@{ctx.workspace.store_object(part)}"
    links = []
    foreign: list[tuple[str, str]] = []  # (the other part, the link)
    for name in intents:
        if name not in by_id:
            raise CadError(
                "E_REF_NOT_FOUND",
                f"dimension intent {name!r} missing",
                "use a dimension intent id from model.intent",
                param="intents",
                allowed=sorted(by_id)[:20],
            )
        intent = by_id[name]
        stored = ctx.targets(intent, part)
        foreign += [(t.partition("::")[0], name) for t in stored if "::" in t]
        targets = [t if "::" in t else f"{ref}::{t}" for t in stored]
        if len(targets) == 2:
            nominal = ctx.call("measure.distance", a=targets[0], b=targets[1]).data["distance_mm"]
        elif len(targets) == 1:
            key = "radius_mm" if intent.params.get("measure") == "radius" else "diameter_mm"
            nominal = ctx.call("measure.radius", entity=targets[0]).data[key]
        else:
            raise CadError(
                "E_PARAM_RANGE",
                f"ambiguous dimension {name!r}",
                "choose one round entity or two distance targets",
                param="intents",
            )
        p = intent.params
        links.append(
            {
                "name": name,
                "nominal_mm": nominal,
                "dir": p.get("dir", 1),
                "plus_mm": p.get("plus_mm", 0),
                "minus_mm": abs(p.get("minus_mm", 0)),
            }
        )
    if not foreign:
        return links, None
    parts, names = (list(dict.fromkeys(column)) for column in zip(*foreign))
    more = f" and {len(names) - 2} more" if len(names) > 2 else ""
    return links, f"with faces of {', '.join(parts)}: {', '.join(names[:2])}{more}"


def parse_chain(ctx: Ctx, chain: list[dict]) -> list[Link]:
    out = []
    names = set()
    allowed = {"name", "nominal_mm", "dir", "dist", "plus_mm", "minus_mm"}
    for i, row in enumerate(chain):
        path = f"chain[{i}]"
        if set(row) - allowed:
            raise CadError(
                "E_PARAM_RANGE",
                f"{path} has unknown fields",
                "choose link fields from allowed",
                param=path,
                allowed=sorted(allowed),
            )
        name = row.get("name", str(i + 1))
        if not isinstance(name, str) or not name.strip() or name in names:
            raise CadError(
                "E_PARAM_RANGE",
                f"{path} needs a unique name",
                "choose a different nonempty string",
                param=f"{path}.name",
            )
        names.add(name)
        direction = row.get("dir", 1)
        if type(direction) is not int or direction not in (-1, 1):
            raise CadError(
                "E_PARAM_RANGE", f"{path} invalid dir", "use 1 to add or -1 to subtract", param=f"{path}.dir"
            )
        dist = row.get("dist", "normal")
        if dist not in ("normal", "uniform"):
            raise CadError(
                "E_PARAM_RANGE", f"{path} invalid distribution", "use normal or uniform", param=f"{path}.dist"
            )
        if "nominal_mm" not in row:
            raise CadError(
                "E_PARAM_MISSING", f"{path} missing nominal_mm", "supply each nominal length in mm", param=path
            )
        lengths = []
        for field in ("nominal_mm", "plus_mm", "minus_mm"):
            value = row.get(field, 0)
            key = f"{path}.{field}"
            if type(value) not in (str, int, float):
                raise CadError("E_PARAM_TYPE", f"{key} must be a length", "use a number or quantity string", param=key)
            number = ctx.convert(value, "mm", key)
            if not 0 <= number < math.inf:
                raise CadError(
                    "E_PARAM_RANGE",
                    f"{key} must be nonnegative",
                    "use magnitudes and dir=-1 for subtraction",
                    param=key,
                )
            lengths.append(number)
        nominal, plus, minus = lengths
        out.append(
            Link(
                name,
                direction * nominal,
                direction * (nominal + (plus - minus) / 2),
                (plus + minus) / 2,
                dist == "uniform",
            )
        )
    return out


def evaluate(ctx: Ctx, links: list[Link], method: str, samples: int, seed: int, sigma: float) -> dict[str, Any]:
    nominal = math.fsum(link.nominal for link in links)
    center = math.fsum(link.center for link in links)
    variance = [link.std(sigma) ** 2 for link in links]
    std = math.sqrt(math.fsum(variance))
    weights = [link.half for link in links] if method == "worst" else variance
    total = math.fsum(weights)
    data = {
        "nominal_mm": nominal,
        "std_mm": std,
        "contributions": {
            "cols": ["name", "pct"],
            "rows": [[link.name, 100 * w / total if total else 0] for link, w in zip(links, weights)],
        },
    }
    if method == "mc":
        import numpy as np

        rng = np.random.default_rng(seed)
        sums = np.full(samples, center, dtype=float)
        for link in links:
            ctx.check_cancel()
            if link.half:
                sums += (
                    rng.uniform(-link.half, link.half, samples)
                    if link.uniform
                    else rng.normal(0, link.std(sigma), samples)
                )
        low, high = map(float, np.quantile(sums, [0.00135, 0.99865]))
        data.update(p00135_mm=low, p99865_mm=high, std_mm=float(np.std(sums)))
    else:
        half = total if method == "worst" else sigma * std
        low, high = center - half, center + half
    data.update(min_mm=low, max_mm=high, range_mm=high - low)
    return data

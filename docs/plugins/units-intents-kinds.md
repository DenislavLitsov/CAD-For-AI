# Units, intent kinds and model kinds

## Units

A parameter or metric name ending in `_<symbol>` carries that unit (longest registered suffix wins:
`inertia_g_mm2` is `g_mm2`). Plugins add units:

```python
from cad_for_ai.plugin import register_unit

register_unit("n_per_m", dimension="force/length", si_factor=1.0, strings={"N/m": 1.0, "kN/m": 1000.0}, step=0.01)
```

- `strings`: accepted spellings -> SI factor (or `(factor, offset)` for temperatures); `"2 kN/m"` converts to 2000
  and is echoed in `meta.converted`; another dimension gives E_UNIT_DIMENSION.
- `step` is the step to which replies round values in this unit. Values below 1000 steps keep four digits (None: six
  digits for all).
- Register the unit before an op or profile kind that uses it is registered (import order in your module).

A rate parameter can use its complete registered unit symbol as the name when the symbol
contains `_per_` and the annotation declares that exact unit. For instance, the raster tracer
accepts `mm_per_px: Annotated[float, Unit("mm_per_px"), Range(gt=0)]`. Its schema includes
`x-unit` so clients can discover the scale. `0.025 cm/px` converts to the numeric value
`0.25`. See [the complete example](../recipes/sketch_from_image.md).

## Intent kinds

Intents are typed design requirements stored with a model and carried through every op (`W_INTENT_LOST` when a
target disappears); `check.intent` compiles them into op calls.

```python
from cad_for_ai.plugin import register_intent_kind

register_intent_kind(
    "max_sag", targets="1", params={"max_mm": "mm"}, doc="sag of a span", near_policy="warn", compile=compile_max_sag
)
```

- `targets`: how many selectors the intent takes (`"0" "1" "2" "1+"`); `params`: name -> unit symbol or type.
- `compile(intent, model, ctx)` returns op calls `[{"op", "with", "checks": {metric: (cmp, limit)}}]`.
- `near_policy`: what a value inside the accuracy band on the failing side gives (`warn` or `fail`).

## Model kinds

```python
from cad_for_ai.plugin import register_model_kind

register_model_kind("dots", DotsModel, ext=".dots.json", conversions={"pointcloud": dots_to_cloud})
```

The class is a frozen dataclass subclass of `Model` with `kind = "dots"` and `version_hash`, `bbox`, `save(stem)`
and `load(stem)`; `conversions` map a target kind to a function, which `ctx.load(ref, kind)` uses.

## Schemas

`register_schema("myformat-1", fn)` adds the JSON Schema 2020-12 of an extension file format; files are validated
with all problems reported at once (E_SCHEMA_INVALID).

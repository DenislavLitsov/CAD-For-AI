# Profile kinds

Profiles are named parameter sets (`printer:fdm_generic_0.4`, `material:pla`) that ops take as `ProfileRef`
parameters and read with `ctx.profile(ref)`. A plugin adds a kind with its key schema:

```python
from cad_for_ai.plugin import register_profile_kind

register_profile_kind(
    "belt", required={"pitch_mm": "mm", "width_mm": "mm"}, optional={"teeth": "count"}, doc="a toothed belt"
)
```

Keys map to a unit symbol (`mm`, `deg`, `g_cm3`) or a type (`count`, `str`, `bool`, `ratio`). The schema
`profile-<kind>-1` is generated; every profile file is validated on load and E_PROFILE_INVALID lists all problems.

A profile file is `<kind>/<id>.json` with `kind`, `id`, optional `inherits` (an id of the same kind, merged key by
key) and `source` (the standard, handbook or datasheet class behind the numbers):

```json
{"kind": "belt", "id": "gt2_6", "source": "timing-belt datasheet class (2 mm pitch)", "pitch_mm": 2.0, "width_mm": 6.0}
```

Search order: workspace `cadforai_profiles/<kind>/`, the user config directory, plugin data directories
(`Plugin(data=...)` holding `profiles/`), the package. `cadforai profile ls belt` and `cadforai profile show
belt:gt2_6` list and show them.

In an op: `belt: ProfileRef = "belt:gt2_6"`, then `ctx.profile(belt)["pitch_mm"]`; profiles are cache dependencies,
so editing one recomputes. In tests: `with testing.profile("belt", "t1", {...}) as ref:` gives a temporary, validated
profile. Register a plugin unit before a kind that uses it ([units](units-intents-kinds.md)).

# model.script

Run a design script (build123d, CadQuery, manifold3d) into named models with intents.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `script` | `FileIn \| None` | `null` | a .py file of the workspace. |
| `source` | `str \| None` | `null` | the script as inline source. |
| `params` | `dict` | `{}` | the script's params (unit strings convert). |
| `entry` | `str` | `"build"` | the function to call. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

Choose at most one of `script`, `source`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `parts` | str | list | part names the script returned |
| `tags` | count | scalar | tags set by the script (tag() calls and their faces) |
| `intents` | count | scalar | intents the script declared |
| `rebound` | count | scalar | face names re-matched against the previous version |
| `converted` | str | list | unit strings of params converted: params.<key>: <text> -> <value> |

## Interpretation

A child process, killed at the timeout; allow_scripts=false refuses it. Several parts are saved as
<base>-<part>, models.out their assembly; <base> is save_as, else the file stem (inline script_<sha8>).
A repeated call runs again when a file, module, package or model the script used has changed, or a file it
wrote; always when it starts a program or calls an op that is never stored (io.write).

[Diagnostics](../errors.md) include `E_SCRIPTS_DISABLED`, `E_TIMEOUT`, `E_TOOL_FAILED`, `E_PARAM_UNKNOWN`, `E_DEP_MISSING`, `E_REF_NOT_FOUND`, `W_BODIES_FAULTY`.

## Example 1

a 10 mm cube with a max_mass intent

Pass this object to the MCP tool `cad_call`. For `cadforai model.script --json -` send just `params` on stdin.

```json
{
  "op": "model.script",
  "params": {
    "source": "import manifold3d as m3d\nfrom cad_for_ai.script import intent\ndef build(s=10.0):\n    intent('max_mass', ['all'], max_g=5.0)\n    return m3d.Manifold.cube((s, s, s))\n"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "intents": 1,
    "parts": [
      "script_e7bf0294"
    ],
    "rebound": 0,
    "tags": 0
  },
  "method": "exact_mesh",
  "models": {
    "out": "script_e7bf0294@v1"
  },
  "ok": true,
  "op": "model.script@1.0.0",
  "summary": "tags 0, intents 1, rebound 0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `intents` | 1 | 0.0 |

## Example 2

a trusted local script converts 2 cm to a 20 mm side before building the cube

Pass this object to the MCP tool `cad_call`. For `cadforai model.script --json -` send just `params` on stdin.

```json
{
  "op": "model.script",
  "params": {
    "params": {
      "side_mm": "2 cm"
    },
    "source": "import manifold3d as m3d\nfrom cad_for_ai.script import P, design\n@design(params={'side_mm': P(10.0, 'mm', ge=1, le=100)})\ndef build(side_mm):\n    return m3d.Manifold.cube((side_mm,) * 3)\n"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `intents` | 0 | 0.0 |

## Verification

- [`tests/ops/model/test_script.py::test_default_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_script.py)
- [`tests/ops/model/test_script.py::test_dashed_save_as`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_script.py)
- [`tests/ops/model/test_script.py::test_infinite_loop_times_out`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_script.py)
- [`tests/ops/model/test_script.py::test_scripts_disabled_file_and_inline`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_script.py)
- [`tests/ops/model/test_script.py::test_inline_source_runs_like_a_file`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_script.py)
- [`tests/ops/model/test_script.py::test_duck_typed_val_wrapped_is_accepted`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_script.py)
- [`tests/ops/model/test_script.py::test_names_stable_when_a_parameter_moves_a_hole`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_script.py)
- [`tests/ops/model/test_script.py::test_parts_tags_and_intents`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_script.py)
- [`tests/ops/model/test_script.py::test_what_a_script_reads_is_a_cache_dependency`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_script.py)

[Related operations](../capabilities.md#model) · [Agent guide](../agent-guide.md) · `cadforai describe model.script --format json`

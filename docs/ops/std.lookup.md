# std.lookup

Get sourced dimensions or properties without constructing a model.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `table` | `str` | required | table name, e.g. ISO4762, iso261, bolt_grades, sheet_gauges or bearings_ball. |
| `key` | `str \| None` | `null` | first column, e.g. M6, 8.8, 16 or 608. Omit for all rows. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `row` | table | map | one record for key |
| `rows` | table | table | the whole table when key is omitted |
| `source` | str | scalar | source of the selected record or table |

[Diagnostics](../errors.md) include `E_REF_NOT_FOUND`, `E_REF_SYNTAX`, `E_SCHEMA_INVALID`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai std.lookup --json -` send just `params` on stdin.

```json
{
  "op": "std.lookup",
  "params": {
    "key": "M4",
    "table": "iso4762"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 0
  },
  "data": {
    "row": {
      "drive_s_mm": 3,
      "head_d_mm": 7,
      "head_h_mm": 4,
      "size": "M4",
      "socket_depth_mm": 2,
      "source": "ISO 4762:2004",
      "thread_length_mm": 20
    },
    "source": "ISO 4762:2004"
  },
  "method": "analytic",
  "ok": true,
  "op": "std.lookup@1.0.0",
  "summary": "iso4762 row M4"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `row.head_d_mm` | 7 | 0 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai std.lookup --json -` send just `params` on stdin.

```json
{
  "op": "std.lookup",
  "params": {
    "key": "8.8",
    "table": "bolt_grades"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `row.proof_mpa` | 580 | 0 |

## Example 3

Pass this object to the MCP tool `cad_call`. For `cadforai std.lookup --json -` send just `params` on stdin.

```json
{
  "op": "std.lookup",
  "params": {
    "table": "iso7089"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `rows[0].d1_mm` | 2.2 | 0 |

## Verification

- [`tests/ops/std/test_lookup.py::test_grade`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_lookup.py)
- [`tests/ops/std/test_lookup.py::test_plugin_formats`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_lookup.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.lookup --format json`

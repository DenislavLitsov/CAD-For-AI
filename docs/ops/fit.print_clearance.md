# fit.print_clearance

Read the printer's signed clearance for a joint. Calibrate with print.fit_gauge.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `printer` | `ProfileRef` | `"printer:fdm_generic_0.4"` | printer profile with fit settings. |
| `joint` | `sliding\|running\|press\|snap\|pip_radial\|pip_face\|pip_bridge` | `"sliding"` | pip means print in place. pip_radial is the gap on one side. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `clearance_mm` | mm | scalar | signed gap from the profile, negative for interference |
| `source` | str | scalar | printer profile and exact setting |

[Diagnostics](../errors.md) include `E_PROFILE_INVALID`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai fit.print_clearance --json -` send just `params` on stdin.

```json
{
  "op": "fit.print_clearance",
  "params": {
    "joint": "pip_radial"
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
    "clearance_mm": 0.35,
    "source": "printer:fdm_generic_0.4 fit.pip_radial_mm"
  },
  "method": "analytic",
  "ok": true,
  "op": "fit.print_clearance@1.0.0",
  "summary": "pip_radial clearance 0.35 mm from printer:fdm_generic_0.4"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `clearance_mm` | 0.35 | 1e-10 |

## Verification

- [`tests/ops/fit/test_print_clearance.py::test_joints`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_print_clearance.py)

[Related operations](../capabilities.md#fit) · [Agent guide](../agent-guide.md) · `cadforai describe fit.print_clearance --format json`

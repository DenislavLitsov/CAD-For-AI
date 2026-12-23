# print.fit_gauge

A fit gauge: one labelled print-in-place sample per clearance, smallest first.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `fits_mm` | `list[float] mm` | `[0.2, 0.25, 0.3, 0.35, 0.4, 0.5]` | clearances to try (each in (0, 2] mm, listed once). |
| `kind` | `pin\|slot\|hinge` | `"pin"` | pin = d6 pins in holes; slot = 4 mm keys in slots; hinge = small pip hinges (radial fit; pins and knuckles grow with large fits). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `fits` | table | table | per sample, smallest fit first: fit_mm gap_mm (kernel min_gap) x_mm |
| `samples` | count | scalar | samples on the gauge |

## Interpretation

Samples lie along x, smallest fit first. The plate of pins and slots has a cut corner at the smallest fit
(face <feature>.mark). Hinge samples come off the bed one by one: the k-th has k notches in one leaf (in a
long gauge a wide notch counts five). Faces are named <feature>.<role>[<fit>] (pin/hole, key/slot,
hinge_a/hinge_b/mark), so the agent can measure any sample. gap_mm is the kernel's min_gap between the
sample's two parts (polygon-exact construction: it equals the label). Print it with the printer's settings;
the smallest sample that moves freely is the fit to use (fit.pip_radial_mm and others).

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

two d6 pins in their holes: each pin's clearance is its label

Pass this object to the MCP tool `cad_call`. For `cadforai print.fit_gauge --json -` send just `params` on stdin.

```json
{
  "op": "print.fit_gauge",
  "params": {
    "fits_mm": [
      0.2,
      0.3
    ],
    "kind": "pin"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
  },
  "data": {
    "fits": {
      "cols": [
        "fit_mm",
        "gap_mm",
        "x_mm"
      ],
      "rows": [
        [
          0.2,
          0.2,
          0
        ],
        [
          0.3,
          0.3,
          11.6
        ]
      ]
    },
    "samples": 2
  },
  "method": "exact_mesh",
  "models": {
    "out": "fit_gauge1@v1"
  },
  "ok": true,
  "op": "print.fit_gauge@1.0.0",
  "summary": "pin gauge, 2 samples 0.2, 0.3 mm; measured gaps equal their labels (< 1e-9 mm)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `fits[0].gap_mm` | 0.2 | 1e-06 |
| `fits[1].gap_mm` | 0.3 | 1e-06 |

## Verification

- [`tests/ops/print/test_fit_gauge.py::test_pin_gaps_equal_labels`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_fit_gauge.py)
- [`tests/ops/print/test_fit_gauge.py::test_slot_and_hinge_gaps_equal_labels`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_fit_gauge.py)
- [`tests/ops/print/test_fit_gauge.py::test_a_cut_corner_marks_the_smallest_fit`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_fit_gauge.py)
- [`tests/ops/print/test_fit_gauge.py::test_loose_hinge_samples_can_be_told_apart`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_fit_gauge.py)
- [`tests/ops/print/test_fit_gauge.py::test_bad_fits`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_fit_gauge.py)
- [`tests/ops/print/test_fit_gauge.py::test_hinge_gauge_takes_every_fit_up_to_2_mm`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_fit_gauge.py)

[Related operations](../capabilities.md#print) · [Agent guide](../agent-guide.md) · `cadforai describe print.fit_gauge --format json`

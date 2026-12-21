---
op: check.cnc
since: "1.0.0"
stability: stable
kernels: [mesh]
tier: P0
---

# Check CNC tool access, pocket depth and internal corner radius

Separate a deep-pocket warning from an internal corner that the selected cutter cannot reach.

When the machine profile gives travel limits, add `stock_allowance_mm` per side and
`fixture_reserve_mm` per machine axis. Review `usable_travel_mm` and each row of `setup_travel`
before interpreting the access findings.

## Run the example

From a clone with the [development environment](../quickstart.md) active, start in the repository root.
These commands work in Bash and PowerShell. Use a fresh output folder for each run.

```sh
mkdir demo-cnc_pocket
cd demo-cnc_pocket
python ../examples/cnc_pocket/example.py
```

The [Python example](../../examples/cnc_pocket/example.py) prints one JSON object.
A shorter check you can run separately is

```sh
cadforai check.cnc model=fixture:pocket_block
```

## Compare the two cuts

The script runs `check.cnc` with `tools=["tool:endmill_4"]` and a top approach along −Z.
Both parts have a 10 mm wide pocket. The end mill radius is 2 mm.

| Metric | Original | Revised |
| --- | ---: | ---: |
| Depth | 50 mm | 30 mm |
| Depth / width | 5 | 3 |
| Corner radius specified | 0 mm | 2.5 mm |
| Inaccessible area | 0 mm² | 0 mm² |

The original has `CNC_DEEP_POCKET` and `CNC_INNER_RADIUS`. Both findings disappear on the
revised example. The radius reported from the revised polygon is about 2.49 mm.
A zero hidden area alone cannot prove that the tool fits the inside corners.

For a real job replace the fixture with the reference from `io.read`. Supply the actual machine
and tool profiles and the allowed setups. The generic profile screens depth ratios above 4.
Use a real CAM check for holder reach, collision and workholding.

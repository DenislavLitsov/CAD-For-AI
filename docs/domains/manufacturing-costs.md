# Estimate manufacturing costs

Use these operations for a breakdown in the workspace currency. The caller
supplies prices and rates. There are no market prices or exchange rates in
the calculation. The examples below use illustrative prices.

| Process | Cost equation | Supply when known |
|---|---|---|
| [FDM](../ops/cost.fdm.md) | kilograms of filament × price per kg + hours × printer rate | `mass_g`, `time_h` or `toolpath` |
| [CNC](../ops/cost.cnc.md) | fixed setup + hours × machine rate | `time_h` |
| [Sheet metal](../ops/cost.sheet.md) | kilograms of blank × price per kg + cut metres × price per metre | `mass_g`, `cut_length_m` |

Read `data.cost_money`, `currency`, the component charges, `estimated` and
the `basis` table. Derived quantities trigger `W_ESTIMATE`. A supplied
quantity remains authoritative when the other input needs an estimate.
The operation cannot verify the provenance of a supplied amount. A time
copied from a slicer still has the slicer's uncertainty.

Use numeric rates in the configured currency. For example, 25 in
`price_money_per_kg` means 25 currency units per kilogram. The default
currency is USD. Money labels with another currency are rejected. Zero is
an explicit value. Omit an unknown quantity. The response rounds currency
amounts for display. Retrieve exact digits with `cad_show` or
`cadforai show r:ID data.cost_money` before summing several parts.

## Price an FDM job

Run `slice.run` on a pinned revision and use its `models.toolpath`. For
existing G-code use [gcode.read](../ops/gcode.read.md). Verify the file,
material and revision yourself. A toolpath can contain several instances
or different models. Its full job is charged at the single supplied
material density and price. Inspect [gcode.stats](../ops/gcode.stats.md)
for material by feature and time. Then send these parameters to
`cost.fdm`, substituting your actual references and rates.

```json
{
  "model": "part@v3",
  "printer": "printer:fdm_generic_0.4",
  "material": "material:pla",
  "price_money_per_kg": 25,
  "rate_money_per_h": 1,
  "toolpath": "job@v1"
}
```

All extruded feature volumes, including support, contribute to the mass.
The time comes from the slicer estimate or feed moves in the job. Supply
one of `mass_g` or `time_h` to replace the corresponding input. With both
known, omit `toolpath`. A 100 g job taking two hours at these rates costs
2.50 + 2.00 = 4.50.

For an early comparison, omit the toolpath too. The geometry estimate
samples horizontal layer midpoints in the supplied print orientation.
Walls use the outer and inner line widths. An inner region receives sparse
infill only where the adjacent roof and floor layers cover it. The estimate
omits supports, skirts, purge and waste. Missing time uses deposited volume
divided by `flow_mm3_s` with an additional fraction `overhead_ratio`.
The illustrative defaults are 5 mm³/s and 0.25. Replace them with values
measured on similar jobs. Use a slicer for large or complex meshes.

## Price machining time

Run `cost.cnc` with measured or CAM-derived time when available.

```json
{
  "model": "fixture:cube", "machine": "machine:cnc_3axis_generic",
  "setup_money": 10, "rate_money_per_h": 60, "time_h": "120 min"
}
```

This returns 130. Omitting `time_h` uses an approximate milling model.
The bounding box grows by `stock_extra_mm` on each side. The removed
volume divided by `cut_width_mm × cut_depth_mm` gives the roughing
distance. Surface area divided by `finish_step_mm` estimates a finishing
distance. Divide their sum by the assumed feed. The default feed is a
quarter of the machine profile's feed. These inputs are placeholders for
cost comparisons. They do not specify operating settings. The estimate
excludes rapid moves, tool changes, workholding, material and labor.

## Price an unfolded blank

```json
{
  "model": "fixture:part_sheet_l", "sheet": "sheet:al5052_2mm",
  "price_money_per_kg": 20, "cut_money_per_m": 2
}
```

For missing quantities, `cost.sheet` recognizes an ordinary solid with
`sheet.from_solid` as needed, checks its thickness and uses
[sheet.unfold](../ops/sheet.unfold.md). Net flat area × sheet thickness ×
density gives the material mass after conversion to grams. The cut length
includes hole perimeters and excludes bend lines. Account separately for
stock waste, kerf, piercing, lead-ins, forming and finishing. For stock
purchased by gross area, supply its allocated mass directly.

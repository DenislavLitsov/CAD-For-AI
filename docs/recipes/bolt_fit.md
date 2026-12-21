---
op: calc.bolt
since: "1.0.0"
stability: stable
kernels: [analytic, mesh]
tier: P1
---

# Estimate bolt preload and ISO size limits for a bearing housing

Screen a bolt torque and a housing pilot using an M6 screw and the nominal outside diameter of a 608 bearing.

If you have tightening measurements, add `torque_range_nmm` alongside the nut factor range. Use
`min_preload_n` to check the weakest case as well as proof use at the highest tension.

## Run the example

From a clone with the [development environment](../quickstart.md) active, start in the repository root.
These commands work in Bash and PowerShell. Use a fresh output folder for each run.

```sh
mkdir demo-bolt_fit
cd demo-bolt_fit
python ../examples/bolt_fit/example.py
```

The [Python example](../../examples/bolt_fit/example.py) prints one JSON object.
A shorter check you can run separately is

```sh
cadforai fit.iso286 nominal_mm=22 hole=H7 shaft=g6
```

## Read the two calculations independently

The bolt example assumes a grade 8.8 coarse-thread M6 bolt and nut factor 0.2.
An illustrative torque of 10,000 N·mm gives about 8,333 N preload from `T / (K d)`.
Look at the tensile stress area, proof load and utilization returned in `data.bolt`.
The example also supplies illustrative nut factors from 0.12 to 0.25, giving roughly
6,667 to 13,889 N at the same torque. The nominal check passes but the highest preload
exceeds proof. `data.bolt_verdict` is therefore `fail` even though the example ran
successfully. Read [the sensitivity example](../domains/calculators.md#vary-the-nut-factor).
These estimates are sensitive to friction. The example is not a torque specification or a
check of the assembled joint's strength. Obtain joint-specific limits and account for loads
and installation scatter.

The housing example takes the 22 mm nominal OD from `std.bearing`. It applies `fit.iso286`
to the housing and a hypothetical g6 pilot of the same basic size.

| Feature | Lower limit | Upper limit |
| --- | ---: | ---: |
| H7 housing | 22.000 mm | 22.021 mm |
| g6 pilot | 21.980 mm | 21.993 mm |
| Diametral clearance | 0.007 mm | 0.041 mm |

The pilot represents a separate mating part. An actual bearing ring has manufacturer-specific
tolerances. Use its specified size limits with `fit.stackup` before drawing a conclusion about
the ring-to-housing fit. See [fits and cutting](../domains/fits-and-cutting.md) for a signed chain.

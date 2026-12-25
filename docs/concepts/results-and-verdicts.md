# Read a CAD result and decide what to do next

Every call returns an envelope. The command line prints it as JSON. In Python the envelope
exposes attributes such as `ok`. Over MCP a client receives the compact result from `cad_call`.
Keep the envelope until you know whether execution succeeded and the requirement was met.

## Four questions to answer in order

1. **Did the call finish?** A `j:` identifier denotes a job. Wait for its result with
   `cad_job`. Repeating the original call may submit duplicate work.
2. **Did it execute?** On `ok=false`, inspect `error.code`, `error.msg`, `error.param`
   and `error.fix`. A suggested `retry` can change the model, settings or method.
   Verify the change is acceptable before trying it.
3. **What was established?** Look for `verdict`. A measurement without constraints
   can succeed with no verdict. In a check, inspect the failing or missing evidence.
4. **How reliable is it?** Read `method`, `accuracy`, `warn` and the model revision.
   Where relevant, report defaults such as material, printer and mesh tolerance.

| Verdict | Action |
| --- | --- |
| `pass` | Report which requirement was checked and with what evidence. |
| `warn` | Read the near-limit values and warnings. Explain why the result may change with resolution or assumptions. |
| `fail` | Show the unmet limit, actual value, location or entity, and a way to verify a revision. |
| `incomplete` | List the missing inputs or checks. Obtain that evidence before recommending acceptance. |
| no `verdict` | Nothing was judged. Report the numbers, and do not call the result a pass. |

A `pass` always comes with at least one row in `checks` that compares a value with a limit. The row says what
was judged, and nothing else was. A path for a milling machine passes when the cutter reaches the whole outline.
That says nothing about clamps or collisions. Operations that build, measure, plan or price something have no
verdict. Some judge only when they get a limit: `scan.register` needs `max_rms_mm`, `calc.weld` needs
`allowable_mpa`. A pipeline without an assertion or a checking step has none either.

CLI status 1 covers a failed or incomplete check. Preserve standard output even on nonzero
exit. See [diagnostic codes](../errors.md) for execution errors and other exit statuses.

## Two useful negative controls

Run these separately. Both commands deliberately return status 1.

```sh
cadforai fit.check hole=fixture:tube:id_mm=10::tube.inner shaft=fixture:cylinder::cylinder.wall nominal_mm=10
cadforai check.intent model=fixture:cube
```

The first command completes with `ok=true`, `verdict="fail"` and `shaft_ok=false`.
The 10 mm hole and 10 mm shaft leave no diametral gap. The default H7/g6 fit at this
size needs at least 0.005 mm. A 9.992 mm shaft gives 0.008 mm of clearance and passes
the size check. You can try it by changing the shaft selector to
`fixture:cylinder:r_mm=4.996::cylinder.wall`.

The second result has `verdict="incomplete"` and `W_NO_INTENTS`. Zero failed checks
cannot establish that the cube meets a requirement when no requirement was attached.
See [how to add an intent](pipelines-and-intents.md).

## Retrieve just the evidence you need

- Use `--detail summary` for triage or `--fields mass_g,volume_mm3` for selected
  data. A field projection can omit the verdict or accuracy, so first inspect a
  normal result for a decision.
- Copy the actual `id` into `cadforai show r:ID data.mass_g` or the MCP tool
  `cad_show`. This recovers the stored value without rerunning geometry.
- For a table, match each row with its `cols`. Use the complete result before
  concluding a particular row or finding is absent.
- `models` holds geometry references for new calls. `files` holds paths for the
  user. Preserve sidecar files when exporting data with names and intents.
- In Python, `call(...).unwrap()` gives the full-precision result of a successful
  call. A completed check can still fail, so test its `verdict` explicitly.

See the [agent guide](../agent-guide.md) for an end-to-end loop and
[agent interfaces](../domains/agent-interfaces.md) for job, session and transport options.

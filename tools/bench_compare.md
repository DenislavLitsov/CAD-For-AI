# Compare scripted CAD workflows and operation search

Use this companion to [the CLI benchmark](../docs/benchmark.md) to compare two ways to run the same
tasks. It also measures how often operation search retrieves a workflow step from the task title.
Everything runs locally. No account, external model, slicer executable or paid service is required.

For an [independent calculation](../docs/benchmark.md#independent-calculations-for-a-second-set-of-tasks)
use `python tools/bench_reference.py`. That runner uses a separate set of dimensions,
an STL and a synthetic G-code file. It checks each result against both a predeclared
expectation and a program that uses only the Python standard library. The `search_at_3`
scores have the same meaning in both runners. The independent set designates the last
operation in each executed workflow as the target. For an ASCII-only report the digest
verification below works for both tools. Use `ensure_ascii=True` for `bench_reference.py`.

## Run from the repository root

Use an environment with the installed `cadforai` command and the same Python package. Install the B-rep
extra for the complete set. Start with a small subset and save new reports outside the source tree.

```sh
python tools/bench_compare.py --discovery-only
python tools/bench_compare.py 04_cut_area 05_sliding_fit
python tools/bench_compare.py --output ../candidate-comparison.json
```

The runner writes one JSON report to stdout and progress to stderr. `--output` additionally creates a
new file and refuses to replace one. Each task records an input hash covering its parsed definition,
expected answers and any G-code fixtures. The report includes the engine, Python and principal dependency
versions, a runner hash and an operation catalog hash. Record the source commit separately. For any
previous release, run the same scripts with the previous installed engine in its own environment.
Compare task IDs, input hashes and runner hashes before comparing results. Use the original
`tools/bench.py --baseline` for its CLI output growth check.

## What is compared

- **CLI** runs the existing [task definitions](../bench/tasks) through the installed command with
  `--fields`. Each operation incurs one external round trip. All returned JSON counts.
- **Python** runs one local script per task. The script calls `cad_for_ai.call` in the same order, with
  the same parameters and fields. Intermediate references come from rendered answers. The script returns
  a JSON array with each step's selected fields, including intermediate model references and verdicts.
  It removes envelope keys `ok`, `id`, `op`, `meta` and `summary` after checking success. The client
  receives this array once per task. The script receives no answer key.
- Each lane uses its own profile and a new workspace per task. The first lane alternates between tasks.
  Both lanes must meet the same numerical tolerances and exact string and boolean expectations.
  A correct engineering `fail` or `incomplete` may be an accepted answer. Compare the recorded values in
  `tasks[].cli.calls` and `tasks[].python.calls`. Missing totals indicate a failed lane.
- `operations` counts public calls. Internal evaluations within sweeps, reports or searches are excluded.
  `round_trips` counts separate client requests. `elapsed_ms` is one wall-clock observation including
  setup, process startup, execution and validation. Run repeated trials on an idle machine, with the
  same task order, before interpreting timing. Cold caches and concurrent work can dominate.
- `output_tokens` uses the project's UTF-8 byte estimate on each returned response. Requests, script
  generation, tool descriptions, actual tokenizer behavior and reasoning costs are outside this measure.
  Both lanes use the same CAD engine. These results cannot establish an AI's weekly usage, an independent
  calculation of geometry or an advantage over third-party tools.

## Read the search control

`--discovery-only` skips execution. Success means the probes ran. Inspect `search_at_3` to see the
actual hits. The full comparison includes these probes too. Both methods receive the public task title
alone and search the same catalog of implemented operations. The registry uses its normal ranked search.
The control counts distinct words shared with each operation's name, summary and keywords, excluding
common English function words. Ties use alphabetical order. Each method returns at most three names.

| Metric | Interpretation |
| --- | --- |
| `target_hits` | Tasks whose designated operation appeared. For multi-step tasks the targets are the sweep, kerf offset, scan deviation and final STEP inspection. |
| `tasks_with_any_step` | Tasks with at least one relevant operation. For example, STEP writing or reading helps even if the final inspection operation is missing. |
| `steps_hit` / `steps_possible` | Distinct workflow operations retrieved, counted once per task. A four-step workflow cannot fit in three results. |

Review individual rankings under `tasks[].search`. Titles can be ambiguous and the fixed examples are
public. This is a retrieval check. An independent agent study would still require new prompts, blinded
agents and evidence that each agent chose an appropriate workflow and interpreted its results.

## Verify a report

The report digest covers every field except the digest itself. Compare it with a separately retained
copy to detect changes. This checksum does not authenticate the author.

```python
import hashlib
import json
from pathlib import Path

report = json.loads(Path("../candidate-comparison.json").read_text(encoding="utf-8"))
expected = report.pop("report_sha256")
body = json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
assert hashlib.sha256(body.encode()).hexdigest() == expected
```

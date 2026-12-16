# Follow local workspace changes

A CAD tool can change a model while a viewer or another agent has it open. To follow those changes without
polling every model, read the local `.cadforai/events.jsonl` stream. Each complete line contains one ASCII
JSON object. This stream is a notification channel. The version list and saved results are authoritative.

The following example makes a small part, reads its dimensions, repeats the call from cache and checks that
the result still refers to the same part version. Run it in an installed Python environment. It uses a fresh
temporary workspace.

```python
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from cad_for_ai import call
from cad_for_ai.core.workspace import Workspace

with TemporaryDirectory() as folder:
    ws = Workspace(Path(folder))
    part = call("mesh.primitive", shape="box", size_mm=[10, 20, 30], save_as="block", workspace=folder)
    assert part.ok
    first = call("measure.bbox", model="block", workspace=folder)
    repeat = call("measure.bbox", model="block", workspace=folder)
    assert first.ok and repeat.ok
    assert repeat.meta["cached"] and first.id == repeat.id
    record = ws.result(first.id)
    assert record["params"]["model"] == "block"
    assert record["inputs"]["model"] == part.models["out"]
    lines = (ws.state / "events.jsonl").read_text(encoding="ascii").splitlines()
    events = [json.loads(line) for line in lines]
    assert events[-1]["ev"] == "end" and events[-1]["cached"]
```

## Read changes in order

Each event has a Unix timestamp `t` in seconds and a `by` object with `via`, `client` and `pid`.
The channel can be `python`, `cli`, `mcp`, `jsonl`, `worker`, `job` or `viewer`. A launcher can set
`CADFORAI_CLIENT` to identify its application. These labels help with attribution and provide no authentication.

| Event | Information | Suggested response |
| --- | --- | --- |
| `start` | `call`, `op`, first model reference or null | Mark a call in progress |
| `model` | `name`, `v`, `hash`, `kind`, `op`, `parent_v`, `race`, `result` | Reload the exact new version or show that a newer one exists |
| `result` | `id`, `op`, `ok`, `verdict`, model `inputs`, `findings` count and `call` | Associate the result with those versions |
| `end` | `call`, `op`, `ok`, `ms`, `result`, `cached`, `error` and `job` | Close the progress indicator, check for errors or track the job separately |
| `gc` | `dropped` pairs of model names and version numbers | Invalidate items that no longer exist |

Match `start` and `end` by `call`. A nested calculation can produce several results under one call. A
cache hit can reuse an existing result without another `result` line. The `end` of a job submission confirms
launch only. Use `cadforai job wait` with the returned job ID to wait for the calculation itself. If a
`model` event has `race=true`, inspect its `parent_v` and the latest version before making further changes.

The local viewer adds a `jobs` event to its own event stream when recent detached job
reports change. Retrieve `GET /api/v1/state` again and inspect `background`. A row
contains the job ID, operation, state, update time, optional progress fraction, optional
result ID, optional error code and a stale flag. The viewer reads status files only
and keeps its most recent 16 job folders. This event is specific to the viewer.
Use `cad_job` with `action="wait"` and the same job ID to retrieve the actual result.

## Read related outputs together

A single operation can return several saved models. For instance, `mesh.split` can
return `models.above` and `models.below`. A sliding `gen.enclosure` returns the
assembly in `models.out` as well as a base and lid. The runtime publishes the final
output names together in one replacement of the local version list. A reader can
refresh that list at the first output notification and see the completed group.
This also applies to a multipart `model.script` result and to versions renewed on a
cache hit. Each changed name still has its own event. Reusing an unchanged version
can leave its previous result ID in the history and generates no new model event.

Use the returned `models` mapping to identify the exact revisions. For example, in
a fresh workspace call `mesh.split` on `fixture:cube` with `save_as=sections`.

| Plane in successive calls | Above and below versions | Volumes in mm³ |
| --- | --- | --- |
| `plane:z=4` | `sections-above@v1`, `sections-below@v1` | 600 and 400 |
| `plane:z=7` | `sections-above@v2`, `sections-below@v2` | 300 and 700 |
| `plane:z=4` again, with a cache hit | `sections-above@v3`, `sections-below@v3` | 600 and 400 |

New cache entries record which geometry belongs to each saved output version.
If you restore a different history or remove old geometry, the next request can
recompute the outputs even when some of the original files remain. If the project
changes during publication, inspect the latest versions and the error before
retrying. A matching version number alone cannot verify a restored project.

If publication fails, the writer leaves the previous saved names intact.
Another process can still publish its own changes. Separate calls,
nested generator steps, explicit plugin saves, files and the final result record
have their own lifetimes. Wait for call completion or the job result before reading
the report. Always recheck the selected version before an edit.

## In-memory inputs

Passing a live Python model directly to an operation records its content identity as
`model:<hash>` in stored parameters. This also applies to models nested in part lists
or assembly mappings. Geometry arrays, temporary kernel objects and model metadata
stay out of those parameters. The digest identifies the input. Save the model first
and pass its pinned revision if an agent or viewer needs to reopen it by name.
This change applies to new records. Existing workspaces and caches are left intact.

## Recover after a gap

- Read complete newline-terminated records and retain an unfinished final line until the next read.
  Close the file between reads to allow rotation on Windows.
- On invalid JSON, a `lost` count, `cut=true`, replacement or truncation, refresh from the workspace.
  `cadforai ws models` lists the versions. `Workspace.result(id)` reads a saved result.
- An append can be dropped under lock contention or write failure. The writer normally reports that count on
  its next successful append. Logs rotate at 8 MiB and retain one previous file, `events.1.jsonl`. A reader
  that reconnects after an outage should begin with a fresh snapshot.

## Keep project contents private

The result event contains only schema-declared model references. For example, assembly input `parts.lid` can
identify `panel@v3`. An entity such as `panel@v3::top` contributes only the model and version. Inline scripts,
pipeline bodies and arbitrary strings stay out of these notifications. Model names, file paths and client
identifiers can still reveal project information.

The full saved record is local and can contain sensitive inputs. Its `params` field has coerced parameters.
Its `inputs` field also pins resolved references, including nested parts and qualified face names. Treat an
older result without `inputs` as potentially stale. Public CLI and MCP response fields remain unchanged.
Keep the entire `.cadforai/` directory private.

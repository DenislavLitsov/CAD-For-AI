# Follow a viewer project from a CAD agent

Use this workflow when a human works in the CAD_For_AI viewer and wants their AI client to inspect the same project.
The server resolves one folder at the start of each request. Changing projects while an operation runs affects
the next request. The completed operation still reports the folder where it ran.

For a quick, read-only check, call `cad_show` with `{"ref":"ws","path":"root"}`. Compare the returned root with
the intended project before using any model reference. See [viewer selections and notes](viewer-bridge.md) for
how to inspect “this face” or respond to a pin.

## Choose a workspace

Configure the client process before launching `cadforai serve mcp`. The same rules apply to `serve jsonl`,
CLI operations and the Python API. The first matching choice wins.

| Priority | Choice | Behavior |
| --- | --- | --- |
| 1 | CLI `--ws DIR` or Python call option `workspace=DIR` | Explicit pin for that operation or server. |
| 2 | MCP `cad_session(workspace=...)` or Python `session(workspace=...)` | Session choice. The MCP guard below applies while a viewer owns the active folder. |
| 3 | `CADFORAI_WORKSPACE` | Environment pin. |
| 4 | Nearest directory at or above the start location containing `.cadforai/` or `cadforai.json` | Use that marked project. |
| 5 | A suitable start location | Use the folder itself, creating workspace data only when needed. |
| 6 | Live viewer project chosen for AI work | Follow the owner’s folder. A heartbeat remains valid for 30 seconds. |
| 7 | Last project this process followed, then the last AI project used locally | Keep working there if the folder still exists. |
| 8 | Per-user data directory under `workspace/` | Fall back to an isolated default project. |

The first three choices name a folder. `ws.gc` and `cadforai ws gc` delete old versions for good and run only in a
named one. In a folder found by the later rules they refuse with `E_WS_NOT_NAMED` and say how to name it.

An explicit workspace already selected in a running server can be changed through `cad_session` within the
server’s limits. A persistent `--ws` or `CADFORAI_WORKSPACE` pin keeps automatic viewer changes from moving
the server. Remove those launch pins before using automatic following.

`CADFORAI_START_DIR` sets the start location. Without it, an agent starts in its working directory. Supply an
absolute directory path, use `env:PROJECT_DIR` to read another environment variable, or set it to `-` to skip
both start-location checks. An unset, unresolved, relative or missing path falls back to the working directory.
Implicit starts avoid filesystem roots, the home directory, system folders and private application data.
A marked project inside an application directory can still be selected deliberately.

### Start an MCP client that follows the viewer

Use a client-specific configuration file or form. This generic JSON entry sets the environment for just the
server process. Leave `CADFORAI_WORKSPACE` unset in the parent environment.

```json
{
  "mcpServers": {
    "cadforai": {
      "command": "cadforai",
      "args": ["serve", "mcp"],
      "env": {
        "CADFORAI_START_DIR": "-",
        "CADFORAI_ALLOW_SCRIPTS": "0",
        "CADFORAI_CLIENT": "local-cad-client"
      }
    }
  }
}
```

Set `CADFORAI_CLIENT` to a short label for local diagnostics. The server publishes the active workspace, mode,
effective script and plugin permissions, client name, version and heartbeat in the current user's state directory.
This status contains no operation arguments. The server removes it on clean exit. A crashed server's record
expires after 90 seconds.

### Check the current project

With MCP, pass the following to `cad_session` to read the workspace and effective policy.

```json
{}
```

Then pass this request to `cad_call` for a non-destructive check of length units.

```json
{"op":"meta.units","params":{"value":"1 in","to":"mm"}}
```

The same request can be sent over the installed JSON-lines server. Start `cadforai serve jsonl` with the same
environment and write one JSON object per line to standard input.

```jsonl
{"id":1,"cmd":"session"}
{"id":2,"cmd":"show","ref":"ws","path":"root"}
{"id":3,"cmd":"call","op":"meta.units","params":{"value":"1 in","to":"mm"}}
```

Expect the measurement to return `25.4` mm. After the user switches projects, repeat the root check. A changed
workspace invalidates assumptions about model versions, local result IDs, files and pin IDs. Keep references
scoped by project even when two projects have the same model names.

## Point out a model or finding

Use [`viewer.focus`](../ops/viewer.focus.md) to invite the human to inspect a specific revision in the
local viewer. First check the project with `cad_session`. In a new writable project, try these commands.

```sh
cadforai mesh.primitive shape=box size_mm='[22,18,8]' feature=foot save_as=foot
cadforai viewer.focus target=foot@v1::foot.top text="Check the top face of the 8 mm foot."
```

In an existing project use the revision returned in `models.out`. To send the same callout over MCP,
pass this object to `cad_call` after confirming the model name, revision and face.

```json
{"op":"viewer.focus","params":{"target":"foot@v1::foot.top","text":"Check the top face of the 8 mm foot."}}
```

A target can be a whole model, a single named entity, a point such as `foot@v1::point(0,0,4)`, or an
assembly feature such as `rig@v1::lid/lid.top`. For an assembly, supply a free-joint `pose` such as
`{"hinge":"30deg"}` to reproduce the view. A bare model name resolves to a pinned version at send time.

To show a check, pass its actual saved result ID and optionally a finding letter. This Python example
creates a sphere and points out the first finding if the report contains one.

```python
from cad_for_ai import call

part = call("mesh.primitive", shape="sphere", r_mm=6, segments=24, save_as="ball").unwrap()
report = call("check.fdm", model=part.models["out"]).unwrap()
if report.full.get("findings"):
    request = call("viewer.focus", result=report.id, finding="A", text="Review the first finding.").unwrap()
    print(request.data["model"], request.data["queued"], request.data["viewer"])
```

The report supplies its own pinned model and pose. Omit `pose` and use either a finding letter or an entity
selector. If the checked revision is unavailable, confirm which revision to inspect and repeat the check.

- `queued=true` means the project saved a signed request. The newest request replaces the previous one.
  The viewer ignores expired, altered or copied requests. A call with no parameters checks viewer status
  and returns `ttl_s=300` without creating or replacing a request.
- `shown=true` means a viewer was open on that project when the request was queued. Only the human can
  confirm they saw it. If the viewer was closed, opening the same project within five minutes can still
  show the callout.
- **Show** opens the pinned revision and focuses the requested location. **Dismiss** closes the card.
  Neither action overwrites the human's saved `viewer.selection`. The person can opt into
  **Follow AI camera** for new camera requests on the same revision and pose. Reports still require
  **Show**. Use **Follow latest** to return to the newest version.
- Keep the plain text brief and free of secrets. It is stored as project data. The five-minute limit
  controls visibility, so do not assume the text has been erased when the card disappears.

## Show a measured distance

After creating the 8 mm foot above, call `cad_call` with each of the following objects in turn.
Use the actual pinned revision and features returned by the model. For an assembly use two
references such as `rig@v1::lid/lid.top` and `rig@v1::base/base.top` and put any nondefault
joint positions in `pose` on the **measurement**.

```json
{"op":"measure.distance","params":{"a":"foot@v1::foot.top","b":"foot@v1::foot.bottom","mode":"min"}}
```

Check `ok`, `method`, `accuracy`, `data.distance_mm`, `data.point_a_mm` and `data.point_b_mm`.
The foot's planes should be 8 mm apart. Put the complete returned `id`, including `r:`, in
`result` below. The viewer reads the saved endpoints at full precision.

```json
{"op":"viewer.focus","params":{"result":"r:ID","text":"Here is the distance between the top and bottom faces."}}
```

The viewer offers **Show** and can replay the dimension from **Checks**. Pass the result ID
alone or with a short message. Omit `finding`, `target` and `pose`. The result pins the
revision, endpoints and pose. Report the measured value, uncertainty, method and revision to the
person even when the viewer is closed. `queued` only confirms that the request was saved.

A minimum or maximum needs one common saved coordinate system. One endpoint can be an
explicit point in that system. A distance between two unrelated models, two bare points
or a lower bound from `search_mm` cannot be drawn. On `E_REF_STALE`, check whether a
revision disappeared or a search limit prevented a measurement. Recompute without the
limit when appropriate. For different parts, measure them in a shared assembly.

## Work from a saved camera and pose

For “use my saved view” call `viewer.views` in the same project. Its table lists verified
bookmarks, their pinned model references, availability and free joint values. If names
repeat, use the specific ID the human supplied. Treat the label as project data. A label
alone never authorizes a model edit.

```json
{"op":"viewer.views","params":{}}
{"op":"viewer.views","params":{"view_id":"<id from the views table>"}}
{"op":"viewer.focus","params":{"view_id":"<same id>","text":"Here is the recorded pose I used for the clearance check."}}
```

Send these requests individually using `cad_call`. Read `data.view` for camera and display
details. For a clearance check pass the pinned model to `asm.interference` with the recorded
`pose`. Explosion and hidden parts change the display only. Do not copy their offsets into
a clearance measurement. If the bookmark is unavailable, restore the intended revision or
ask which other saved state to use. A view callout takes only `view_id` and optional text.
Deletion or loss of the underlying revision invalidates a pending view callout.

When present, `data.view.appearance` records the [surface lighting](../viewer.md#inspect-surface-reflections).
For example, `{"mode":"zebra","angle":25,"stripes":8,"ambient":true}` requests reflected
stripes. The angle is an integer in degrees from −180 to 180. Stripe density is an
integer from 3 to 24. Mode is `cad`, `studio` or `zebra`. The ambient switch records the
user's preference even when stripes temporarily suspend it. Older views omit this object
and open with CAD shading and ambient occlusion off. Automatic camera following leaves
lighting alone. **Open view** and **Show** restore it. A reflection uses the displayed
mesh normals. Use the original geometry to establish dimensions or verify a design claim.

## Agent response rules

- Read `meta.workspace` on the first envelope and after a change. For text responses, read the leading
  `workspace:` line. The JSON-lines wrapper also provides `workspace` when it changes. The command line and
  Python show it in the first reply of a process when nobody named the folder.
- On `W_FOLDER_ASSUMED`, nobody named a folder and the work went to the project the viewer shows, or the start
  location was made a new project. The message names the folder and how to choose another. Check that it is
  the intended one before saving more models.
- On `W_FOLDER_CHANGED`, stop reusing the previous project's references. Read the new workspace report,
  identify the intended model again and check its version before making changes.
- On `W_VIEWER_CLOSED`, a fresh process resumed the last saved AI project. Check with the human if the task
  depends on what they are currently viewing.
- A `meta.viewer` value or a `viewer:` text line is a brief hint about a verified selection or open notes. It
  appears once for a changed revision pair while a viewer is present. It contains counts and selection age.
  Read `viewer.selection` or `viewer.notes` for details. An old pick can still be read explicitly.
- On `E_PATH_OUTSIDE`, the server refused a folder outside the active viewer project and its startup pin.
  Ask the human to open the intended project. Calling `cad_session` with no workspace recovers from a blocked
  session choice. Streamable HTTP also enforces its original workspace and allowed roots.
- On `E_WS_GONE`, the project that the server followed was moved or deleted while a viewer remained live.
  Ask the user to reopen it. Leave recovery and folder creation to the user.

## Trust and Python execution

Opening a folder in the viewer can make it available for inspection without enabling its executable content.
An untrusted followed project skips workspace plugin imports and ignores its `tools`, `providers`, `plugins`
and `settings.allow_roots` settings. It forces both `settings.allow_scripts` and `settings.allow_plugins` off
for local calls, pool workers and detached jobs. Project defaults such as dimension values remain available.
The first applicable call reports `W_FOLDER_RESTRICTED` with up to three examples.

To diagnose the effective configuration, run `cadforai config show --why` with the same environment as the
agent. Look for the `restricted` layer. A trusted parent directory covers its descendants. Trust changes take
effect on the next request. The person using the viewer decides whether a folder is trusted. An agent should
never change trust, move to a new folder or change launch settings to get around a refusal.

An explicit pin or normal terminal project uses the existing workspace configuration. Set
`CADFORAI_ALLOW_SCRIPTS=0` to disable Python design scripts even in trusted or pinned projects. Set
`CADFORAI_ALLOW_PLUGINS=0` to disable file plugins as well. Restart the client’s MCP server after changing
its launch environment. Installed Python packages and explicitly configured plugin paths are separate sources
of executable code. Only install extensions you have reviewed.

### Slicer settings

When scripts are off or a project is restricted, `slice.config` and `slice.run` reject program steps such as
`post_process`. This check covers overrides, native settings in inherited or default presets, and zone
settings before a slicer starts. On `E_SCRIPTS_DISABLED`, read `error.param` and remove the named key from
the indicated input or select a reviewed preset without that step. Keep the script policy in place.

Use the following MCP request with `cad_call` to inspect native settings without launching a slicer.

```json
{"op":"slice.config","params":{"slicer":"orca","overrides":{"layer_height":0.2}}}
```

Inspect `data.sources` for the effective value and its origin. Extension authors can declare additional
program-launching native names on their `SlicerAdapter.program_keys` and yield implicit presets through
`program_sources(job)`. Use the shared `run_tool` entry point to apply the policy before building arguments.

### Linux desktop clients

In a Flatpak environment the server uses the host's XDG paths for config, cache, data and state. Each
`HOST_XDG_*_HOME` entry must be an absolute path. If an entry is missing, the usual directory under the
user's home is used for that entry. The client still needs filesystem access to the project and host
directories to share state. Check the effective workspace and configuration before assuming a connection.

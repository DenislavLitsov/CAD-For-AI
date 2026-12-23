# Connect an AI client to a local CAD project

Use a client that can launch a local Model Context Protocol (MCP) server over
standard input and output. The client starts a private CAD_For_AI process and
sends it tool requests. The interactive [viewer](viewer.md) is optional for
measurements and useful when someone wants to point at a particular feature.

Use **`cadforai connect setup CLIENT`** for a copyable fragment, **`detect`** to
inspect recognized user settings and **`status`** for recent local activity.
These commands are read-only. You can also [review and apply a change](#review-and-apply-a-change)
or [recover an earlier entry](#recover-an-earlier-entry). An installation changes
one local client's settings. It does not sign you in to an AI provider.

Generate settings on the machine that runs the client. The setup fragment
includes the absolute launcher path on that computer. Keep local paths,
client settings files and backups private.

## Test the local MCP server

From **Projects → Connect an AI**, choose **Test local MCP**. A local client starts
the same stdio launcher that this installation would offer a new client. You can run
the check in a terminal too.

```sh
cadforai connect self-test
```

This checks the server without an AI account. It needs the MCP dependencies in the
selected installation. It creates a temporary profile and project, turns off project
plugins and scripts in the child process, and closes the client and server when the
test ends. It does not open a user's project or execute an entry from a client's
settings. You can run it before deciding which AI app to connect.

A successful JSON report contains `ok=true`, `step="complete"`, the engine version,
transport, tool count, operation, `size_mm=[10,10,10]`, `volume_mm3=1000`,
`watertight=true`, `stored=true`, `verified_tools=7`, `pipeline="pass"` and elapsed
milliseconds. A standard numeric SDK version appears as `sdk` when available.

The runner uses all seven tools. It compares the working directory from `cad_session`
and `cad_show`, finds `measure.summary` with `cad_find`, reads its schema through
`cad_describe`, calls `cad_call` on `fixture:cube` and retrieves the same volume by
result ID. It uses `cad_run` to assert that the volume is 1,000 mm³ and checks the
job list through `cad_job`. If a calculation returns a job, it waits for that job.
The temporary ID and folder are omitted from the report. That result disappears with
the temporary project. Running this diagnostic leaves the selected client's own
connection status unchanged.

| Observation | Next step |
| --- | --- |
| `E_DEP_MISSING`, exit 4, `dependency="missing"` | Choose an engine with the MCP extra or a complete offline kit. |
| `E_DEP_MISSING`, exit 4, `dependency="import_failed"` | This engine has MCP but could not load its dependencies. Repair the installation or update its MCP extra, then repeat the test. |
| `E_TIMEOUT` or exit 6 | Wait for other heavy local CAD work to finish and try again. |
| `E_TOOL_FAILED` or exit 5 | Check `step` for the failed stage. Run **File → Check Engine**, then verify or repair the local engine. |
| Server check passes, client still waiting | Confirm that your app has the intended entry, restart it and start a fresh conversation. |
| Client can measure the cube, but cannot see a pick | Check the active folder and run the [selection and note exercise](domains/viewer-bridge.md#edit-a-selected-face-and-verify-the-revision). |

The optional extra selects `mcp>=1.21.1,<3`. In an isolated checkout, repeat
`uv pip install -e ".[mcp]"` in the same environment as the selected `cadforai` command.
The [SDK's 1.21.1 release](https://github.com/modelcontextprotocol/python-sdk/releases/tag/v1.21.1)
changed how tool signatures are read. The installation tests reproduced a dependency
import failure on 1.21.0 with Pydantic 2.14.4. The same test environment loaded 1.21.1.
The bundled Windows preview uses its own verified dependencies. Use **Repair** or a
fresh kit for that engine. Leave the client settings alone while repairing the engine.
`connect status` reports package presence and client activity. Use the self-test to
verify that the actual tools can start and run.

A normal self-test reports `target="launcher"`. This checks the command a client will use.
During an installation, `cadforai connect self-test --engine-only` instead starts the
engine that received the command and reports `target="engine"`. An upgrade can therefore
test a new engine while the launcher still points to the previous one. After the switch,
repeat the ordinary test to check the full route from the stable command.

**Copy test request** copies a fixed prompt for the selected AI client. It contains no
project paths, credentials or expected answer. Paste it yourself to check whether the
client can actually use the tools. Compare the returned numbers with the reference
above and check `cadforai connect status`. Asking an external provider can consume
that provider's usage. The local self-test alone cannot determine what a separate
client has installed, launched or selected.

## Tested client versions

These Windows checks used disposable profiles and local commands on 15 December 2026.
Use the rightmost column to verify a connection in your project. The checks did not
send a prompt to a paid model or depend on a particular model's ability to select tools.

| Client | Evidence from the local run | How to confirm your connection |
| --- | --- | --- |
| Claude Code 2.1.87 | Added the user entry through the client. A separate `claude mcp get cad-for-ai` reported Connected. Adding again left it alone. Removal and a final lookup confirmed it was gone. | Run `claude mcp get cad-for-ai`, start a fresh session and request the cube check below. |
| Codex CLI 0.178.0-alpha.5 | The CLI read the generated command, arguments and client identifier from an isolated profile. A repeated add and removal were verified. A separate connected Codex session retrieved the current `gcode.fill` description. | Run `codex mcp get cad-for-ai --json`. In a new session, request the cube check below. |
| VS Code 1.150.0 | The editor's `--add-mcp` command stored the generated server entry in an isolated user profile. The shared Copilot entry was added and removed independently. This check covered settings only. | Use **MCP: List Servers**, start the local server and request the cube check. |
| Python MCP SDK 2.3.0 | A local stdio client discovered all seven tools, read structured schemas and ran example workflows including geometry, file export, slicing and G-code checks. | Run the [MCP printing example](agent-guide.md#export-stl-slice-and-check-g-code-over-mcp) with your local slicer. |

For Claude Desktop, Copilot CLI, Gemini CLI and Cursor-compatible editors, the repository
checks generated settings and local configuration handling. Verify tool execution in your
particular client. The [VS Code configuration reference](https://code.visualstudio.com/docs/agents/reference/mcp-configuration)
explains the separate editor-managed and shared Copilot destinations. Avoid registering
the same server twice in one client.

Use this check before opening a private model.

> Use CAD_For_AI through MCP. Discover the measurement tools, run `measure.summary` on
> `fixture:cube` and return the operation, dimensions, volume and result ID. Stop if the
> tool is unavailable.

The fixture measures 10 × 10 × 10 mm and 1,000 mm³. To distinguish an actual call from
a guessed number, check recent activity with `cadforai connect status` and use the
returned ID in the same workspace with `cadforai show r:ID data.volume_mm3`.

## 1. Check the environment

Follow the [installation guide](quickstart.md). A package installed with `uv tool install`
is available to every client. In a repository checkout, activate the environment that will
remain available to the client and run `uv pip install -e ".[mcp]"` first.

```sh
cadforai connect list
cadforai connect detect
cadforai connect status
```

`list` gives the available configuration formats and client IDs. `detect`
checks known user settings folders and local commands, then reports the
state of the CAD entry in supported files. Finding a folder is a hint that
the app has run on this computer. It cannot prove the app is still installed.
`status` reports whether the current environment can locate the MCP package,
whether a viewer project is active and which local servers have reported recent
activity. Keep using the same Python environment that will serve the client.

## 2. Generate one configuration fragment

With a writable project open in the viewer, choose **Project panel → Connect an AI**.
Choose your AI client in the dropdown. Review its settings and use **Copy settings**
to place the fragment on the clipboard. The preview comes from the same local installation
as the viewer. Keep personal paths private. **Check again** refreshes recent activity,
and **Show diagnostics** reports the local engine version, platform, UI availability and
counts without exposing project paths, notes or session links. Use Escape to dismiss the guide.

For example, choose **one** of these commands to match the client.

```sh
cadforai connect setup claude-desktop
cadforai connect setup claude-code
cadforai connect setup codex
cadforai connect setup vscode
```

Review the output before using it. Keep existing server entries and merge only
the `cad-for-ai` entry into the appropriate configuration section. If a
`cad-for-ai` entry already exists, compare its launcher, arguments and
environment before deciding whether to replace it. A machine-specific path
in a project file can break setup for another contributor.

| Client ID | Where the fragment goes | Starting folder |
| --- | --- | --- |
| [`claude-desktop`](https://modelcontextprotocol.io/docs/develop/connect-local-servers) | `mcpServers` in the desktop app's `claude_desktop_config.json` | Skips the app's starting directory and uses CAD project discovery |
| [`claude-code`](https://code.claude.com/docs/en/mcp) | `mcpServers` in project `.mcp.json` | Reads `CLAUDE_PROJECT_DIR` when supplied |
| [`codex`](https://developers.openai.com/codex/mcp/) | `[mcp_servers.cad-for-ai]` and its `env` section in `config.toml` | Server working directory and CAD project discovery |
| [`vscode`](https://code.visualstudio.com/docs/agents/reference/mcp-configuration) | Editor-managed `servers` in `.vscode/mcp.json` | Workspace folder supplied by the editor |
| [`copilot-cli`](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers) | `mcpServers` in Copilot's `mcp-config.json` | Server working directory and CAD project discovery |
| [`cursor`](https://cursor.com/docs/context/mcp) | `mcpServers` in project `.cursor/mcp.json` for Grok Build / Cursor | Workspace folder supplied by the editor |
| [`gemini`](https://geminicli.com/docs/tools/mcp-server/) | `mcpServers` in Gemini CLI `settings.json` | Server working directory and CAD project discovery |
| `generic` | Copy the `command`, `args` and `env` into a client with local stdio support | Server working directory and CAD project discovery |

Each linked client name opens its configuration reference. Client versions,
organizational policies and managed installations can affect which settings are available.
For a custom installer, `cadforai connect setup codex --format json` prints the
equivalent data as JSON. The default Codex output is TOML with a 60-second
startup timeout. Other targets emit JSON directly.

The default settings turn off Python scripts and workspace plugin files for
this CAD server. They do not disable ordinary model edits or exports. Approve
tools only for projects you intend to change. The client's other tools have
their own permissions. The client can transmit prompts, tool results and
model information to its provider.

## Review and apply a change

### From the desktop Projects page

You can open **File → Projects and Recents → Connect an AI** before creating a model.
Choose your client and select **Check connection**. The app displays the local target and
the latest reported client activity. A saved entry may still be waiting for the client
to start its server. The first test can use the cube described above.

1. Choose **Review connection** to see the proposed entry and its destination. Cancel
   leaves the current settings in place. The app refuses to overwrite an unfamiliar
   launcher, arguments or environment. An edit made during review requires a fresh review.
2. Claude Code uses its own registration command. For Claude Desktop you can choose
   **Review desktop extension** to create a local MCPB and open the system handler.
   Review the extension in the client before installing. The alternative file route
   requires quitting Claude Desktop. For VS Code or Cursor, **Open in editor** requests
   the editor's install flow. Use one method per client to avoid duplicate entries.
3. Use **Copy settings** for a client with manual setup. Keep the copied local paths
   private. Restart the MCP server and select **Check connection** again. Check the
   project indicator before trying an edit. A pinned server may be using a different folder.
4. For a recognized file entry, **Script permissions** lets you review an explicit opt-in
   to Python scripts or turn them off. Project plugin files stay off. You can measure,
   model and print through built-in operations without enabling scripts.
5. To remove an entry, select **Review removal**. Before uninstalling the app, expand
   **Before uninstalling → Find saved connections**. Choose each entry to review it.
   This inventory checks known files for this launcher. Handle registrations made in
   editors, Claude Code and extensions separately. VS Code and Copilot CLI can share
   one file entry.

The desktop picker owns the confirmation dialogs. A model or note cannot request a
permission change. In tests, extension and editor handoffs use stand-ins so the test
cannot change a real client. Check the [client matrix](#tested-client-versions) for the
applications verified directly.

### In the browser or desktop viewer

Open a writable project folder in the local browser or desktop viewer. Select **Project panel →
Connect an AI** and choose a detected client. Choose **Review setup** to
see the managed target file and proposed server entry. Only **Save connection**
writes this change. Choose **Cancel review** to leave the file alone.
If the file changes between review and save, preview it again.

For a file change from a local CLI client, pass the same operation's dry-run `revision`
as `--expected-revision` on the second command. A change to the client, file, action,
backup or requested script permission invalidates the revision. The check is additional
to the explicit `--yes` required for sensitive changes. This option applies to file
edits only. Never pass the flag as permission to import a project or execute its contents.

For an existing managed entry, choose **Review removal** and then **Remove
connection**. A private backup is made before either action. A standalone
file preview or read-only project can still show the copyable settings.
Some clients require their own installation command.

#### Undo a connection change

1. Select the same client and choose **Previous connections**. Choose a snapshot
   by its position, action and local time. The newest one appears first. **Before
   removal** usually contains the previous connection. **Before setup** can
   represent a client that had no CAD connection.
2. Choose **Review restore**. Inspect the target path and proposed entry. The viewer
   accepts a missing entry or the exact default connection for the current installation
   with scripting and project plugins disabled. A different installation, custom command,
   additional environment variables or changed permissions require terminal review.
3. Choose **Restore connection** to bring back the default entry or **Remove connection**
   to return to a state without it. **Cancel review** makes no change. A stale preview
   requires another review. The client may need a restart.

This restores only the CAD_For_AI entry. Other settings, including edits made since the
snapshot, stay in place. The viewer keeps the settings file even if the entry was its only
content. Each applied change saves another backup, so you can review that earlier state too.
The viewer receives a list of IDs, dates and actions. Other servers' settings and backup
contents stay out of the response. See the terminal instructions for whole-file recovery.

### In the terminal

Here is a complete example for an existing Cursor configuration folder.
Substitute a client ID from `list`. These commands inspect, preview, install
and recheck the entry in order. Only the third command changes settings.

```sh
cadforai connect detect cursor
cadforai connect add cursor --dry-run
cadforai connect add cursor
cadforai connect detect cursor
```

`preview cursor` is shorthand for `add cursor --dry-run` after
`cadforai connect`. The output identifies the path, method, proposed operation
and whether additional confirmation is necessary. A repeated installation of
an identical entry leaves the file and its modification time unchanged.

Use the following table to choose the right integration. Managed changes apply
to **user settings**. Manually copied fragments can also target the project
or editor configurations described above.

| Client | Managed change and recovery |
| --- | --- |
| Claude Desktop | Prefer the [desktop extension](#package-a-local-claude-desktop-extension). For the JSON fallback, quit the app fully before `add` or `remove`. The process check needs `psutil`. The file resolver considers the conventional roaming location and Windows packaged app locations, using recent MCP log timestamps to distinguish them. Review the chosen path. |
| Claude Code | `add` and `remove` invoke [Claude Code's own CLI](https://code.claude.com/docs/en/mcp) with user scope. The tool checks the entry with `claude mcp get cad-for-ai`. It never rewrites Claude Code's user file directly. Undo an addition with `remove`, or add the server again after removal. |
| Codex | Edits the `mcp_servers.cad-for-ai` tables in the user configuration under `CODEX_HOME` or the default `.codex` directory. Python 3.11 and later use the standard TOML parser. On Python 3.10 the MCP extra installs Tomli. Without a parser, copy the output of `cadforai connect setup codex` manually. |
| VS Code and Copilot CLI | Both managed targets share the [Copilot user configuration](https://code.visualstudio.com/docs/agents/reference/mcp-configuration) under `COPILOT_HOME` or `.copilot`. Choose one ID and keep using that ID for recovery. Removing the shared entry affects both clients. Manual `setup vscode` uses the editor's separate `servers` format. |
| Grok Build / Cursor | Edits the user-level `.cursor/mcp.json` server map. A preview also provides a local client installation link. |
| Gemini CLI | Edits the user-level `.gemini/settings.json` server map. |
| Generic | Copy the generated values into the client. The client owns its settings. |

For file-based integrations, the client folder must exist. Open the client
once before running setup. Files must be valid UTF-8 JSON or TOML up to
1 MiB. JSON comments, duplicate keys and unsupported TOML layouts require a
manual review. For a syntax error, use `setup CLIENT` to obtain the fragment
without reading the existing file. Never paste the entire settings file
into an AI chat to troubleshoot it.

For managed files, an unrecognized entry named `cad-for-ai` requires extra confirmation.
Inspect it locally and verify that replacing it is intentional before passing
`--yes`. A symbolic link to another regular file in the same folder also
requires explicit confirmation. Redirection to a different directory is refused.

Claude Code manages its own user settings. If the lookup fails, the scope is ambiguous
or the command, arguments or environment differ from the generated entry, the helper
stops. Inspect `claude mcp get cad-for-ai` locally. Keep any custom settings you need
and resolve the difference through Claude Code before retrying. The helper also
verifies the resulting entry or confirmed removal through a second lookup.

To review a client-specific Python script permission, run
`cadforai connect add cursor --allow-scripts --dry-run`. If you trust the client
to run Python code on your computer, use the same command with `--yes` in
place of `--dry-run`. A plain `add cursor` returns the entry to the default
permissions. Workspace trust rules can further restrict execution.

### Recover from a launcher setup error

The managed launcher from 0.1.5 and the Claude Desktop extension from 1.1.0 can return
application error `41001` to an MCP client when they cannot start the engine. A client
can also see a short diagnostic on standard error and exit status 3. Check
`error.data.action` before retrying.

| Action | Human step |
| --- | --- |
| `setup` | Open **CAD for AI → Engine setup** and choose a trusted local installation. |
| `repair` | Verify or repair the selected engine. If the extension points to a missing executable, rebuild it after setup. |
| `permissions` | Check application permissions with the administrator and use an approved installation. |

After recovery, run **Test local MCP** and restart the AI client. An agent should report
the requested action and wait for the user to finish setup. It cannot infer that the
project is missing or that the user wants a different engine. These diagnostics do not
grant permission to change client settings, trust a project or enable scripts.

### Package a local Claude Desktop extension

```sh
cadforai connect bundle claude-desktop --dry-run
cadforai connect bundle claude-desktop
```

The second command builds a private [MCPB extension](https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md)
at the path it reports. Open the file in Claude Desktop, review the extension
and approve installation there. The extension runs the local CAD launcher
through Node with standard input and output. Its script option starts off.
Use the client's extension settings to remove it. Choose either this route
or the JSON entry to avoid duplicate servers.

## Recover an earlier entry

The following commands first preview removal, then remove the entry, list
local backups, preview undo and restore the latest previous entry.

```sh
cadforai connect remove cursor --dry-run
cadforai connect remove cursor
cadforai connect backups cursor
cadforai connect restore cursor --dry-run
cadforai connect restore cursor
```

The manager keeps the ten most recent file backups for each client.
These owner-only copies can include credentials for unrelated servers.
The history lists IDs and dates without their contents. Use `--backup ID`
with `restore` to select an earlier entry. Entry restoration preserves
other changes made since the backup. A settings file created by this tool
can be removed when its contents have otherwise stayed unchanged.

Whole-file recovery is a separate action. A preview with
`cadforai connect restore-file cursor --backup ID --dry-run` reports how many
top-level sections would change and whether the file would be removed.
**Whole-file recovery can erase other client settings added since that
backup.** Inspect the current file locally. Only when restoring the entire
file is necessary, replace `--dry-run` with `--yes`. A backup from a different
location or one that fails the integrity check cannot be applied.

## 3. Prove a request worked

Restart the server from the client or open a fresh client session. A first
measurement can use a built-in box even if the viewer is closed. Ask the agent
to make this call through `cad_call`.

```json
{
  "op": "measure.mass",
  "params": {
    "model": "fixture:box:x_mm=10,y_mm=20,z_mm=30",
    "density_g_cm3": 2.7
  }
}
```

The expected mass is **16.2 g**. Check `meta.workspace` in the first response
or use `cad_session` to see which project is active. Back in the terminal,
use your actual client ID in place of `claude-desktop`.

```sh
cadforai connect status claude-desktop
cadforai connect check claude-desktop
```

Both commands report the same evidence. `status` returns success when it can
produce the report. `check` returns 0 if a matching server has observed client
activity, 1 if it has no confirmed activity and 4 if there is also no MCP package
in this environment. A confirmed call can still have an unsuccessful operation
result. Inspect [the actual envelope](concepts/results-and-verdicts.md).

| State | What was observed |
| --- | --- |
| `not_seen` | No recent stdio server record with that exact client tag. A pre-existing manual setup may lack the tag. |
| `waiting` | The server started and has yet to record client information or an active request. Try the box measurement. |
| `restart` | A server is still running from before the most recent managed settings change. Restart the client and make a fresh request. |
| `connected` | A server with a current heartbeat recorded client information or request activity. |

Servers normally refresh their record every 30 seconds. Records expire after
90 seconds, so an abrupt exit may still appear briefly. The report lists each
session's folder mode, script and plugin flags and `viewer_folder`. This last
field compares the reported project with the active viewer project. A null
value means the comparison was unavailable. The client tag aids diagnostics
only. A state report cannot authenticate the application.

### Refresh the operation list after an update

An open MCP connection can still be running the earlier engine, including when its
executable path points to an editable checkout. A connected status confirms recent
activity. To check for a version mismatch, run these commands with the same executable
the client uses.

```sh
cadforai --version
cadforai ops "frame.member" --limit 1 --format json
cadforai ops --planned --format json
```

In the current base catalog, `frame.member` is stable and the planned list is empty.
Local plugins can add their own interfaces. Ask the client for `cad_find("frame.member")`
and `cad_describe("frame.member", format="json")`. If the terminal finds the operation
and the client still calls it planned, reconnect the CAD MCP server in the client or
restart the client, then repeat the lookup. Changing folders with `cad_session` keeps
the same server process. If both tools report a missing dependency, inspect the
operation's `requires` and `reason` in the selected Python environment.

## 4. Work on the same part

Open a project folder with `cadforai view .`, select a face, and ask the agent to
read [viewer.selection](ops/viewer.selection.md). Verify the returned model
revision and selection before requesting a dimension or an edit.
See [how to work with picks and pins](domains/viewer-bridge.md).

If `viewer_folder` is false, compare the viewer project with `cad_session`.
Use the [workspace selection guide](domains/viewer-follow.md) to identify the active setting.
An explicit `--ws` or inherited `CADFORAI_WORKSPACE` can pin the server to a
different project. The generated entry leaves that variable unset.
If the client reports an unavailable executable, regenerate the fragment
from the current environment. A moved or deleted environment invalidates
paths copied previously.

To disconnect, stop or disable the server in the client. If removing a manual
entry, remove only the `cad-for-ai` section you added. Keep independent client
settings intact. For available tools and response formats see
[agent interfaces](domains/agent-interfaces.md) and [the agent guide](agent-guide.md).

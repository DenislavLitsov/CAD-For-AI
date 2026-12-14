# Connect an AI client to a local CAD project

Use a client that can launch a local Model Context Protocol (MCP) server over
standard input and output. The client starts a private CAD_For_AI process and
sends it tool requests. The interactive [viewer](viewer.md) is optional for
measurements and useful when someone wants to point at a particular feature.

`cadforai connect` **prints settings and checks recent local activity**.
It leaves your AI clients and settings files unchanged. It does not launch an
AI application, scan client configuration files or contact a model provider.
The setup fragment includes the absolute launcher path on this computer,
so generate it on the machine that runs the client and keep that path private.

## 1. Check the environment

Follow the [installation guide](quickstart.md) in the repository checkout.
Activate the environment that will remain available to the client.

```sh
uv pip install -e ".[mcp]"
cadforai connect list
cadforai connect status
```

`list` gives the available configuration formats and client IDs.
`status` reports whether the current environment can locate the MCP package,
whether a viewer project is active and which local servers have reported recent
activity. It cannot determine which third-party applications are installed.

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

The generated settings turn off Python scripts and workspace plugin files for
this CAD server. They do not disable ordinary model edits or exports. Approve
tools only for projects you intend to change. The client's other tools have
their own permissions. The client can transmit prompts, tool results and
model information to its provider.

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
| `connected` | A server with a current heartbeat recorded client information or request activity. |

Servers normally refresh their record every 30 seconds. Records expire after
90 seconds, so an abrupt exit may still appear briefly. The report lists each
session's folder mode, script and plugin flags and `viewer_folder`. This last
field compares the reported project with the active viewer project. A null
value means the comparison was unavailable. The client tag aids diagnostics
only. A state report cannot authenticate the application.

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

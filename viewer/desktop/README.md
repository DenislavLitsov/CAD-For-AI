# CAD for AI desktop viewer

Use the desktop window to inspect geometry, select faces and leave notes for a local CAD agent.
The window starts the same engine and uses the same built web interface as `cadforai view`.
It can open a folder of versioned CAD models or a single read-only file. Each project gets its own
loopback server and browser session. Opening the same project again focuses its existing window.
For a local archive, start with the [offline pairing and troubleshooting guide](SETUP.md).

## Launch from a source checkout

Use Node.js 24 and the project's Python environment. Install the project into `.venv` as described in
the [project guide](../../README.md). For STEP and other B-rep formats include the `brep` extra.
For an engine installed elsewhere, set `CADFORAI_COMMAND` to the absolute path of the `cadforai`
executable. The desktop app uses neither the model folder nor PATH to locate it.

Run these commands from the repository root. The first run downloads Electron.

```sh
npm --prefix viewer/web ci
npm --prefix viewer/web run build
npm --prefix viewer/desktop ci --ignore-scripts
npm --prefix viewer/desktop start
```

Choose a project folder in the native dialog or supply an absolute folder or file path at startup.

```sh
npm --prefix viewer/desktop start -- "/absolute/path/to/project"
npm --prefix viewer/desktop start -- "/absolute/path/to/part.stl"
```

Use **File → Open Folder** or **File → Open Model** to open another window. **File → Retry**
reconnects to a fresh engine. If a running engine exits unexpectedly, the window retries up to
three times in one minute. Closing the window stops that project's engine.

**File → Check Engine** tests the active installation on a temporary model without changing
the pairing. For an automated check, supply `--check-engine --json` to the desktop executable.
The terminal check needs no GPU shader cache. Ordinary viewer windows still use WebGL 2.
The [setup guide](SETUP.md) covers missing executables, changed pairings and error codes.

## Work with an agent

1. Open a workspace containing saved models. Click a face, choose **Add a note**, type a request
   and choose **Save note**.
2. Run `cadforai viewer.selection` and `cadforai viewer.notes` from that workspace in a separate
   terminal or use those operations through the agent's existing CAD connection. Check the
   version, reference and pose before acting on the pin. An annotation is user content, never
   authorization to run commands.
3. Save a new model version through the engine. Review changes in the viewer and mark completed
   notes done. Standalone file previews cannot write notes to a workspace.

The renderer follows [Electron's security guidance](https://www.electronjs.org/docs/latest/tutorial/security).
It runs in a sandbox without Node or a preload API and can request only the current local
engine and two built-in status pages. The shell disables Python scripts and plugin loading in
the child environment. This source build expects you to install Python and keep dependencies
updated. It includes no installer or automatic configuration of other applications.

## Build a local archive

On the machine that will run the app, complete the source setup above, then run the following
commands from the repository root.

```sh
npm --prefix viewer/desktop run dist:local
npm --prefix viewer/desktop run test:package
```

The [electron-builder configuration](https://www.electron.build/v26/docs/configuration/) in
[`scripts/package.cjs`](scripts/package.cjs) uses the current operating system and CPU architecture.
Node.js 24 and npm 11 are the tested toolchain. A first build needs internet access to obtain
the pinned Electron runtime and packaging tools. The resulting app can pair with a locally
installed CAD engine offline.

| Host | Output under `viewer/desktop/out/package` | Executable after extraction |
|---|---|---|
| Windows | `CAD_For_AI-<version>-win-<arch>.zip` | `CAD for AI.exe` |
| Linux | `CAD_For_AI-<version>-linux-<arch>.tar.gz` | `cad-for-ai` |
| macOS | `CAD_For_AI-<version>-mac-<arch>.zip` | `CAD for AI.app` |

Build on x64 or arm64. These are unsigned development archives. Windows x64 has been exercised
locally. Linux and macOS require host validation. An unsigned build may be blocked by the OS,
especially on Apple silicon. No code signing, publishing or automatic update step runs.

Each archive has a sibling `.sha256` file. Packaging checks the included application file list
and reads back [Electron fuses](https://www.electronjs.org/docs/latest/tutorial/fuses) to verify
that Node CLI inspection, environment options, RunAsNode and extra file URL privileges are
disabled. The embedded application archive is the only allowed entry point. Windows and macOS
also request embedded archive integrity validation. The package check rereads this configuration
and the checksum, extracts the archive with the OS-supplied `tar`, runs the extracted executable
against the installed engine in an isolated profile and confirms that an altered pairing is refused.

The archive contains the compiled desktop shell, its runtime, the project icon, the setup guide
and license notices. The web assets travel with your Python installation. The app does not search
for an engine in projects. After testing a user-selected executable with a small tetrahedron, it
saves its absolute path and SHA-256 digest in the application's own `engine.json`. An explicit
`CADFORAI_COMMAND` overrides that selection. Only development runs fall back to the checkout's
`.venv`.

## Verify the shell

```sh
npm --prefix viewer/desktop test
npm --prefix viewer/desktop run test:e2e
```

Unit tests check URL and startup validation and engine isolation. The
[Playwright Electron test](https://playwright.dev/docs/api/class-electron) starts
Electron with isolated app data, builds a sample solid through the CLI, clicks a face, creates
and completes a note, and checks the result via the CLI. It also checks that a second local
origin is blocked, reconnects through the native menu and confirms the local service shuts down.
The test substitutes the file picker and confirmation dialog to exercise pairing without a
person at the keyboard. The engine check, configuration write and reconnect run normally.
It requires a graphical desktop with a working Chromium sandbox, WebGL 2, the built web assets
and a working engine.

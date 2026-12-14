# CAD for AI desktop viewer

Use the desktop window to inspect geometry, select faces and leave notes for a local CAD agent.
The window starts the same engine and uses the same built web interface as `cadforai view`.
It can open a folder of versioned CAD models or a single read-only file. Each project gets its own
loopback server and browser session. Opening the same project again focuses its existing window.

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
It requires a graphical desktop with a working Chromium sandbox, WebGL 2, the built web assets
and a working engine.

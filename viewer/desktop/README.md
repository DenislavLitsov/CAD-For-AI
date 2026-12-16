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

The Projects window opens by default. Choose a project folder in the native dialog or supply
an absolute folder or file path at startup. **New project** creates a fresh workspace for you and
your AI. **Try sample gearbox** creates a separate demonstration project ready to inspect.
**Recent projects** shares the viewer's per-user history of project folders, including pins.
Each recent project is rechecked by its signed history ID before a window can open it.

Projects and model windows use the primary display's [work area](https://www.electronjs.org/docs/latest/api/screen)
at startup, with room for borders, title bar and menus. You can resize a window to
review a model beside another application. In narrow windows the project name uses
its own row and the setup steps stack vertically. Scroll the inspector to reach its
controls. **Focus mode** gives the model the full window. Press **Escape** to return.

```sh
npm --prefix viewer/desktop start -- "/absolute/path/to/project"
npm --prefix viewer/desktop start -- "/absolute/path/to/part.stl"
```

Use **File → Open Folder** or **File → Open Model** to open another window. **File → Retry**
reconnects to a fresh engine. If a running engine exits unexpectedly, the window retries up to
three times in one minute. A renderer failure follows the same recovery path. After delays of
0.5, 1 and 2 seconds, a fourth failure stops automatic restarts. Closing the window stops that
project's engine. **File → Projects and Recents** returns to the picker. **File → Engine Setup
and Recovery** opens checks, pairing, offline installation, same-version repair, rollback and redacted diagnostics.

**File → Check Engine** tests the active installation on a temporary model without changing
the pairing. For an automated check, supply `--check-engine --json` to the desktop executable.
The terminal check needs no GPU shader cache. Ordinary viewer windows still use WebGL 2.
The [setup guide](SETUP.md) covers missing executables, changed pairings and error codes.

## Work with an agent

Open **Connect an AI** on the Projects page for setup and a local activity check.
**Test local MCP** verifies all seven core tools, including real measurement, stored
result retrieval and a checked pipeline through the current installation's stdio
launcher in a fresh temporary profile. **Copy test request**
provides a separate prompt for an external client. See the [test instructions](../../docs/connect.md#test-the-local-mcp-server).
Select the client to review the intended file, registration command or application
handoff. See [the setup and permissions guide](../../docs/connect.md#from-the-desktop-projects-page).
For a project you reviewed, **File → Review Folder Trust** can grant or remove trust for
the open project. Its private approval is bound to the current desktop process and project.
The viewer page has no access to this menu action.

To select a portable slicer, open **Local slicers** on the Projects page. The native picker
offers a test with a 10 mm cube before you save a choice. Reopen project windows to load
that selection. See the [slicer setup guide](../../docs/domains/slicing.md#choose-in-the-desktop-app).
To exercise this route with a real local slicer, set `CADFORAI_TEST_PRUSA` to a trusted
absolute PrusaSlicer console executable for the desktop end-to-end test process. The check
uses an isolated application profile and a sample plate.

1. Open a workspace containing saved models. Click a face, choose **Add a note**, type a request
   and choose **Save note**.
2. Run `cadforai viewer.selection` and `cadforai viewer.notes` from that workspace in a separate
   terminal or use those operations through the agent's existing CAD connection. Check the
   version, reference and pose before acting on the pin. An annotation is user content, never
   authorization to run commands.
3. Save a new model version through the engine. Review changes in the viewer and mark completed
   notes done. Standalone file previews cannot write notes to a workspace.

The project renderer follows [Electron's security guidance](https://www.electronjs.org/docs/latest/tutorial/security).
It runs in a sandbox without Node or a preload API and can request only the current local
engine and two built-in status pages. A generated PNG, STL, 3MF or G-code preview from this session
can prompt the native Save dialog. The shell checks the active origin, blob URL, generated filename
and content type. Other downloads are blocked. A separate local-only Projects window has its own
ephemeral session, a fixed list of packaged assets and a dedicated, sender-checked API. A project
page has no access to the install, recovery, diagnostics or desktop file picker commands.
The shell disables Python scripts and plugin loading in the child environment. This source build
expects you to install Python and keep dependencies updated. Client configuration always requires
your own action. See the [launcher guide](../../launcher/README.md) to prepare offline packages.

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

Build on x64 or arm64. These are unsigned development archives. Windows x64 and a Linux
x64 build in Ubuntu under WSL have been exercised locally. Native Linux desktop integration
and macOS still require host validation. An unsigned build may be blocked by the OS,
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

## Build and inspect native packages

These are opt-in local builds for the current host and CPU. The build downloads tools through
the pinned packaging dependencies when needed. It has no publication or signing credentials.

```sh
npm --prefix viewer/desktop run dist:installer
npm --prefix viewer/desktop run test:installer
```

| Host | Output under `viewer/desktop/out/installer` | Behavior |
|---|---|---|
| Windows | `CAD_For_AI-<version>-win-<arch>.exe` | Per-user NSIS installer without elevation or automatic launch. Preserves application data on removal. |
| Linux | `CAD_For_AI-<version>-linux-<arch>.deb` and `.AppImage` | Native Debian package and portable AppImage. On x64 the file names use `amd64` and `x86_64` respectively. |
| macOS | `CAD_For_AI-<version>-mac-<arch>.dmg` and `.zip` | Disk image and application archive for the build host's architecture. |

Build and test on each target host. These packages contain the viewer shell and setup guide.
Engine setup is a separate, local action. The build emits a SHA-256 file for each artifact and
`SHA256SUMS.txt` for the group. The [file list](scripts/package-files.json) specifies the runtime
modules, local pages and metadata. When adding a main process or preload module, update that list.
The build checks it against the TypeScript sources and compares the packed code and pages with
the compiled files. The offline kit verifier checks each required file's bounds and SHA-256 in
desktop 0.1.3 and newer. It can still read older packages. Verification also checks the native
executable fuses, legal files and digests. On Windows it reads the embedded NSIS payload with the
packager's 7-Zip tool, compares the full file list and verifies the exact application archive
without running the installer. Never distribute builder logs, local staging directories, user
profiles or development configuration.

### Linux package verification

Build both targets on Linux with `dpkg-deb` available. The [Linux package checks](scripts/linux.cjs)
read the actual desktop entries from both packages, verify the executable arguments and icons,
and compare the contents of the Electron archive with the staged app. The AppImage uses a
small `AppRun` entry that forwards the original arguments to its own executable. It never
changes the browser sandbox in response to host capabilities. The check compares that
entry byte for byte with the intended script. Verify this again when updating the packager.

The [Electron desktop name](https://www.electronjs.org/docs/latest/api/app#appsetdesktopnamename-linux)
is `io.github.DenislavLitsov.CADForAI.desktop`. This is also the installed desktop filename.
The window class and Wayland application ID use the same name without the suffix.

After both `dist:local` and `dist:installer`, the following optional test exercises the
commands from the extracted Debian package and AppImage in separate temporary profiles.
Use only a trusted local build. The test runs the packaged binaries without registering
the application, executing Debian maintainer scripts or making system-wide changes.

```sh
CADFORAI_TEST_LINUX_INSTALLERS=1 npm --prefix viewer/desktop run test:package
```

In a disposable graphical test session without a hardware WebGL 2 context, use
`CADFORAI_TEST_SOFTWARE_GL=1 npm --prefix viewer/desktop run test:e2e`.
This selects [Chromium's software OpenGL driver](https://chromium.googlesource.com/chromium/src/+/main/docs/gpu/swiftshader.md)
only for the Playwright test application. Renderer sandboxing stays enabled. This exercises
part selection, export, connection review, per-window retry and renderer recovery.
It does not establish hardware rendering performance or change the graphics settings
for users. Test native installation, removal, the machine's graphics driver, window grouping
and portal behavior on a separate target system before distributing a build.

## Prepare a kit for a PC without Python

The Windows packaging command `tools/prepare_offline.py build` accepts
`--python-runtime <absolute-directory>`. Use a freshly obtained, reviewed, standalone
Windows CPython 3.14 tree that matches the kit's CPU and supports `venv` and `ensurepip`.
Use an installation created just for this build. A virtual environment or a personal
interpreter with extra packages is unsuitable. One way to obtain a separate installation
on the build machine is to run the following command in an empty staging directory.

```powershell
uv python install 3.14 --no-config --no-bin --no-registry --install-dir .\runtimes
```

Select the actual patch-version directory, avoiding links. The builder checks the
interpreter's PE architecture, version header, bundled pip wheel, license and standard
library layout. It leaves out site packages, entry scripts and bytecode caches. Review the
runtime source, license and third-party notices before distribution. The resulting kit
requires launcher 0.1.4 or newer. Keep the entire kit together and deliver the manifest
digest independently. With a trusted combined package the desktop `--setup-from` command
can omit `--python`. The user still reviews installation before any package code runs
through the graphical setup.

## Verify the shell

```sh
npm --prefix viewer/desktop test
npm --prefix viewer/desktop run test:e2e
```

To test recovery advice, set `CADFORAI_TEST_NO_MCP` to an absolute path to a separate
trusted engine installed without the MCP extra. Set `CADFORAI_TEST_BROKEN_MCP` to a
disposable test engine with a present but unloadable MCP installation. The corresponding
end-to-end tests click **Test local MCP**, check the distinct repair messages, copy a
test prompt and check the connection again. They verify the diagnostic stays visible and
the client settings file stays byte-for-byte unchanged. These variables apply only to
the test process. Keep the working desktop engine and personal client profiles separate.

For an additional Windows test, build the local archive, then set
`CADFORAI_TEST_BUNDLE` to an approved absolute wheel folder with a private runtime
and `CADFORAI_TEST_BUNDLE_SHA256` to its trusted installation manifest digest.
Run `node --test tests/bundled.install.cjs` from `viewer/desktop`. The test cancels
once, confirms the reviewed kit in a temporary profile, checks the launcher's base
interpreter, opens the sample and asks the packaged executable to check the engine.
The test PATH excludes system Python. The operating system installer is not invoked.

Unit tests check URL and startup validation and engine isolation. The
[Playwright Electron test](https://playwright.dev/docs/api/class-electron) starts
Electron with isolated app data, builds a sample solid through the CLI, clicks a face, creates
and completes a note, and checks the result via the CLI. It also checks that a second local
origin is blocked, reconnects through the native menu and confirms the local service shuts down.
The test substitutes the file picker and confirmation dialog to exercise pairing without a
person at the keyboard. The engine check, configuration write and reconnect run normally.
It requires a graphical desktop with a working Chromium sandbox, WebGL 2, the built web assets
and a working engine.

The Projects tests also create and reopen a real workspace, force the renderer to exit, confirm
recovery to the same folder and load the sample assembly. They check malformed setup data at the
minimum window size, reject invalid project names and verify a saved model PNG without modifying
the system clipboard. Only the test's private directory receives output.

The [compact desktop test](tests/compact.cjs) opens both windows, checks project creation
and engine setup, navigates the last AI client, saves two actual revisions, checks the
last cube direction, undoes a print-bed move and reaches 100% infill. Run it on a small
display as well as a large one. A [Wayland compositor](https://www.electronjs.org/docs/latest/api/browser-window)
can restrict resizing. Check the logged content and work-area dimensions in
device-independent pixels. The initial window must fit before any test resizes it.

After `dist:local`, exercise a complete managed install and rollback with two independently approved
wheelhouses. Supply the following environment variables, then run `npm --prefix viewer/desktop run test:setup`.
This test runs the packaged app in a disposable profile, verifies the stable command before and after
the upgrade, rejects an incorrect digest, restores the previous engine and performs a real STL check.
It does not run a system installer. Allow space for both versioned environments and temporary copies.

| Variable | Value |
|---|---|
| `CADFORAI_TEST_PYTHON` | Absolute trusted Python executable with `venv` and `ensurepip` |
| `CADFORAI_TEST_KIT`, `CADFORAI_TEST_KIT_SHA256` | First local wheel folder and trusted manifest digest |
| `CADFORAI_TEST_UPGRADE`, `CADFORAI_TEST_UPGRADE_SHA256` | Distinct engine version, second folder and digest. A different launcher wheel also exercises refusal without review, approval against the old digest, and backup retention. |
| `CADFORAI_TEST_REPAIR` | Set to `1` for a Windows upgrade kit with launcher 0.1.2 or newer. In the temporary profile the test moves the installed engine command aside, cancels and then confirms repair through Electron. It checks the backup, pairing, restored engine and rollback. |

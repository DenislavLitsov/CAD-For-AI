# Open a CAD project offline

This preview contains the CAD for AI desktop application. It needs a local installation of
`cad-for-ai` with the browser viewer already built. The desktop app uses that installation for
geometry, supported file formats and the interface. You can pair an existing installation or
install an engine privately from a verified wheel folder. The app never downloads updates.

If you have the Windows kit with an `offline` folder, start with
[the offline steps](#install-or-upgrade-from-an-offline-package). The app can copy its
own Python runtime when the kit includes one. Keep the sender's separately confirmed
manifest checksum ready. The steps immediately below are for an existing engine.

## Pair an installed engine

1. For a portable archive, extract the entire archive into one folder. Keep the executable beside
   its resources. For a native package, use your OS installation flow only if you trust its source.
2. Launch **CAD for AI**. On the first screen choose **Choose Engine**. Select your existing
   `cadforai.exe` on Windows or `cadforai` on macOS and Linux. In a virtual environment these
   are under `Scripts` and `bin`, respectively. For a managed installation, use the stable
   executable in `desktop/launcher/venv/Scripts` or `desktop/launcher/venv/bin`.
3. Review the full path before choosing **Test and pair**. Only use an executable you trust.
   Pairing runs it once with a temporary model. If the check fails, choose **Choose Another Engine**
   to retry. The app keeps the previous pairing until a replacement succeeds.
4. Choose a project directory or use **File → Open Model** to inspect a file without sharing
   notes. Use **File → Choose Engine** to change the pairing.

### Linux window and graphics requirements

The Linux desktop entry is `io.github.DenislavLitsov.CADForAI.desktop`. The app needs
a working Chromium sandbox and WebGL 2. If the desktop environment cannot start the
AppImage, use an approved installation or the local browser viewer. Keep the system's
security policy in place. If the 3D view is unavailable, check the graphics driver or
open a WebGL 2 capable browser. **File → Retry** reopens the project that received
the menu action. Other open projects keep their sessions.

## Start a project or return to an existing one

Open **File → Projects and Recents** with Ctrl+Shift+P or Cmd+Shift+P. **New project** (Ctrl+N
or Cmd+N) shows the destination before you create the folder. Enter a unique name up to 80
characters long without path separators. **Try sample gearbox** creates a fresh working project
every time. Each project opens in its own window. Closing Projects leaves your model windows open.

Choose a name under **Recent projects** to reopen a previously verified folder. The list shows
the full path and pinned status. If a folder moved, open it again with **Open folder**.
The history is shared with the local browser viewer. Standalone files stay out of this list.
Older engines may support only the file and folder pickers.

**Open model** supports STL, STEP/STP, BREP, IGES/IGS, 3MF, PLY, OFF, DXF, XYZ, PTS, OBJ, GLB
and glTF with the corresponding engine support. Use self-contained glTF or GLB files. OBJ material
libraries are ignored. Choose **Save PNG** in Details to save the model view through a native dialog.

## Install or upgrade from an offline package

Ask your provider for a complete wheel folder for this OS, CPU and Python version, plus a trusted
SHA-256 checksum for `cadforai-install.json` through an independent channel. The folder should include
the launcher, engine with viewer assets, MCP dependencies and any optional CAD kernels you need.
Installing Python packages runs code with your account's permissions. A checksum alone cannot
establish who supplied that code. Keep the package on a local disk outside any project, without
links or redirected folders. Allow at least 2 GB plus the wheel folder size on the destination disk.

1. Choose **Set up from offline kit**. If an engine is already paired, open
   **File → Engine Setup and Recovery** and expand **Install or upgrade from an offline package**.
   Remove any `CADFORAI_COMMAND` override and restart first.
2. Select **Choose wheel folder**. Paste the 64 hexadecimal characters of the manifest checksum
   supplied separately by your provider. Choose **Check requirements**. This compares the manifest
   and wheel hashes, operating system, CPU and available space without installing anything. Check
   the engine version and Python requirement it shows. The step indicator guides you from the
   folder through verification to review. Editing the checksum or failing a second inspection
   clears the previous result. If the check fails, restore the complete original package or
   choose a trusted replacement and run the check again.
3. If you see **Includes Python**, review the interpreter version and continue to step 4.
   The Windows kit copies a private runtime into this app's data folder at first setup or when
   replacing the launcher. No separate Python installation or PATH change is needed. It leaves
   earlier runtimes in place because a previous engine may need one for rollback.
   For a wheel-only package, use **Choose Python** to select a trusted local interpreter matching
   the kit. Windows can suggest a conventional install location. Check the path yourself. If no
   matching interpreter is installed, use a trusted installation of Python with `venv` and
   `ensurepip`, or pair an existing CAD engine using **Choose engine**.
4. Choose **Review installation**.
   Inspect the version, path, interpreter and checksum. Cancel if any details differ from the
   reviewed package. Choose **Install and test** to proceed. Setup checks the wheel files again
   and runs the interpreter check after approval. Leave Projects open until setup finishes.
5. Open a project and use **File → Check Engine**. For AI clients, configure the stable launcher
   shown in Engine setup with the separate arguments `serve` and `mcp`. Restart each client and
   reopen existing project windows to use the new engine. No client settings change automatically.

The managed installation lives under `desktop` in the application's per-user data directory.
The launcher has its own environment. Each engine has a separate versioned environment. Selecting
the active version checks that installation. Selecting the previous version tests and restores the
local copy. Keep the underlying Python installed. For a private runtime, keep the corresponding
`desktop/python-*` directory. Moving or removing it can disable the AI launcher and its engines.

### Track setup and check the tools

The progress bar describes the current step. Elapsed time continues while the app is
waiting for a local choice or testing an installation. Leave the Projects window open.
Cancelling the native installation review leaves the engine unchanged. If a check fails,
**Copy diagnostics** includes the latest error code without the package digest or path.

Once setup reports that the engine is ready, select **Try sample gearbox**. Move the hinge
and check that the lid turns around its pin. Then use **Projects → Connect an AI →
Test local MCP**. Look for seven tools and a 10 × 10 × 10 mm cube with a verified
1,000 mm³ volume. This runs locally in a temporary project. For a separate client,
choose **Copy test request** and paste it into that client. The local check leaves
client settings alone. No AI account is needed to use the viewer.

### Recognize a package with Python included

The folder named `offline` contains the installation manifest and the wheels. Some Windows kits
also include `python-runtime`. Keep that directory intact. The same manifest checksum covers the
file names, sizes and hashes of this runtime. **Check requirements** reads the package without
starting its interpreter. Setup rechecks the payload and verifies the private copies before use.
An earlier launcher without support for this format needs a reviewed launcher upgrade. A matching
existing launcher keeps its original Python environment.

### Review older installations

If the managed launcher has a current and a rollback version, open **Engine setup →
Manage older engines**. Close project windows and AI clients first. **Find older versions**
checks the ownership receipt and contents. Choose one eligible version, review the version,
file count and size, then confirm **Archive engine**. This moves the installation on the
same disk. It preserves the installation for recovery and keeps the occupied space.
**Find archived versions** offers the reverse move. Restoring an archive keeps the current
and rollback selection. A modified installation, an unrelated directory or a missing
receipt makes the version ineligible. Protect the associated private Python folders too.

Before removing the app, use **Projects → Connect an AI → Before uninstalling → Find saved
connections** to identify settings entries for the current launcher. Review any removals
individually. Check registrations made through external client tools in those applications.
The installer preserves personal data. Updates do not require removing AI connections.

If a reviewed package changes the launcher wheel, close AI clients using the old launcher. Select
a trusted Python interpreter outside the managed environment when prompted. Compare the displayed
old and new launcher SHA-256 values with your trusted records. Choose **Cancel** to keep everything
unchanged or **Upgrade launcher and install** to continue. Setup verifies both installed command
files and their receipt before moving the old launcher to `desktop/launcher-backup-<id>`.
The new environment uses the original command paths. Client settings and projects stay in place.

Launcher 0.1.5 also verifies MCP before it selects a new or repaired engine when that
engine supports the direct test. It starts the candidate in a temporary project and
checks the seven tools, a measured cube, the stored value and a repeatable pipeline.
An earlier engine cannot supply a passing result on behalf of its replacement. Older
kits without the direct test retain their original viewer check. After setup, use
**Projects → Connect an AI → Test local MCP** to verify the selected launcher.

On failure, setup tries to restore the previous launcher. If a lock prevents recovery or setup was
interrupted, stop all CAD processes and preserve the launcher, backup and any `launcher-failed-<id>`
directories. Verify the backup receipt against the previous trusted hashes. With the application
closed, move any incomplete launcher aside and return the verified backup to `desktop/launcher`.
Keep `desktop/engine/current.json` and `engine.json` backed up. Review the selected engine and use
**Check Engine** before starting an AI client. Only remove a stale `desktop/.setup.lock` once you
have confirmed that no setup process is running.

To undo an upgrade, choose **Restore engine …** and review the version. The app tests the earlier
engine before switching. Both versions remain on disk. A successful rollback makes the version
you just left available for a future restore. Preserve both while any client is still using them.
If the app stopped during setup, confirm no installer is running. Keep `desktop/engine/current.json`,
the version it selects and any previous version safe. A stale `.install.lock` or incomplete directory
can block a retry. Have the installation owner review those files before attempting repair.

## Repair the current engine

Use repair if **Check engine** fails after files have changed or disappeared inside the
managed installation. If the engine still works, checking it usually suffices. Installing the
same version again through **Review installation** performs a check. Repair is a separate choice.

1. Close project windows and any AI clients or servers using this installation. Keep Projects open.
2. Select the kit for the **currently selected version** and paste the independently trusted
   manifest checksum. Choose **Check requirements**. A matching managed version and launcher
   make **Review repair** available. You need launcher 0.1.2 or newer and the installation receipt.
3. Use **Review repair** to inspect the file count, backup size, package path, version,
   checksum and rollback version. **Cancel** leaves the installation unchanged. Choose
   **Back up and repair** to keep the damaged installation and rebuild its environment from
   the verified local packages. The app tests the replacement before activating it.
4. Choose **Check engine** and reopen your project. Restart AI clients. The application preserves
   the previous rollback version, project data, client settings and stable command path.

Repair handles the selected engine environment. If the stable launcher itself has changed,
the ownership receipt is missing, or the environment contains links, a project or unexpected
top-level files, keep the existing folders. Pair a separate trusted engine or ask the installation
owner to inspect the files. A failed test normally returns the original installation to its
previous location. Copies under `desktop/engine/.repair-backup-…` remain on disk for review.

### Interrupted repair

If `desktop/engine/.repair.json` remains, the launcher blocks new sessions. Close the app and
stop all CAD processes before inspecting the folder. Preserve a copy of the complete engine
directory, including its hidden files. The marker names the version, backup and original
selection. Have the installation owner compare `current.json` and the saved selection.
When the original selection is still current, move any incomplete replacement aside and
return the corresponding backup's `original` folder to the exact version path. Never overwrite
an existing directory. If the selection has changed or the backup is incomplete, keep both
copies and obtain help from the installation owner before making changes.
Move the marker and any stale setup or install lock aside only after the selection and
directory are consistent and no install is active. The original engine may still need repair.

## Diagnose a problem

- **Engine missing or changed.** Check the installation's `cadforai --version` in a terminal.
  Use **File → Choose Engine** to reselect a moved or upgraded installation. An absolute
  `CADFORAI_COMMAND` overrides the saved path until that environment variable is removed.
- **Viewer assets unavailable.** A source checkout must have a successful web build before
  pairing. Verify `cadforai view --no-open` in a project folder. Use an installation containing
  the web interface and desktop protocol 1.
- **Engine check failed.** Use **File → Check Engine**. Check that the selected installation can
  read STL and that localhost is accessible. A managed launcher also needs the installation's
  `desktop/engine/current.json`. If this record is missing, choose the engine executable directly.
- **Connection lost.** The app attempts three restarts in a minute after an established connection
  drops or a renderer stops. Choose **File → Retry** for a fresh session or **Reconnect windows**
  from Engine setup for all projects. **Copy diagnostics** includes app and runtime versions,
  platform, engine mode, window count and the last error code. It omits paths and sign-in codes.
- **STEP or IGES unavailable.** Check that your engine includes the optional B-rep dependencies.
- **Unable to start.** This local preview is unsigned. Your OS may prevent it from running.
  The Linux app needs a working Chromium sandbox. If blocked by policy, ask your administrator
  or use the browser viewer from your trusted installation. Do not disable system protection.

Pairing stores an absolute executable path and its checksum in `engine.json` in the desktop app's
per-user data directory. It does not modify CAD projects or other applications. A checksum detects
a changed launcher file. It cannot verify the publisher or the rest of the Python environment.

## Check from a terminal or an agent

Run the extracted desktop executable with `--check-engine --json`. A successful check exits
with code 0 and prints `{"ok":true,"engine":"0.1.0","protocol":1}` with the installed version.
A failure exits with code 3 and reports `error.code`, `error.msg` and `error.fix`. The output
omits local paths and sign-in codes. The check never creates or replaces a pairing. On Windows,
capture standard output from the GUI executable or use **File → Check Engine**.

An authorized local administrator or agent can run these commands against a reviewed package.
The second command is an independent recovery action. Replace the executable and all paths with
absolute local paths. On Windows call `CAD for AI.exe` and capture stdout from the process.

```sh
cad-for-ai --setup-from "$wheels" --sha256 "$verified_digest" --python "$interpreter" --json
cad-for-ai --rollback-engine --json
```

Successful changes return `ok`, `engine` and `action` (`install`, `check` or `rollback`).
For a launcher change, the setup command additionally requires
`--upgrade-launcher-from "$approved_old_wheel_sha256"`. Verify that value against the installed
`desktop/launcher/receipt.json` field `wheel`. The new launcher is bound to the reviewed kit digest
passed in `--sha256`. A successful replacement also returns the `launcherBackup` folder name.
These commands change the per-user engine selection. Use them only with explicit authorization.
Test installations should use a fresh, private `--user-data-dir=/absolute/test/profile` and
isolated home, cache and state paths. Verify with `--check-engine --json` using the same profile.

| Code | Next action |
|---|---|
| `E_PAIR_MISSING`, `E_PAIR_INVALID` | Select a trusted local installation. |
| `E_PAIR_CHANGED` | Verify that the upgrade was intentional before selecting it again. |
| `E_ENGINE_OVERRIDE` | Check the absolute executable path in `CADFORAI_COMMAND`. |
| `E_ENGINE_MISSING`, `E_ENGINE_ACCESS` | Check the location and execution permission. |
| `E_ENGINE_START`, `E_ENGINE_PROTOCOL`, `E_ENGINE_UI` | Verify the installation and its viewer assets with `cadforai view --self-test`. |
| `E_ENGINE_TIMEOUT`, `E_ENGINE_CONNECT`, `E_ENGINE_STL` | Retry when other CAD work finishes. Check loopback access and STL support. |
| `E_PAIR_WRITE` | Check space and write permissions for the app's local data. |
| `E_PROJECT_OPEN` | Confirm the project path or select a supported model. |
| `E_ENGINE_RESTART`, `E_ENGINE_BLOCKED` | Check the engine and system policy. Use Retry or restore a known working version. |
| `E_SETUP_MANIFEST` | Compare the manifest digest using a trusted source and check every wheel is present. |
| `E_SETUP_PLATFORM`, `E_SETUP_DISK` | Match Python, CPU and OS to the kit and check free space. |
| `E_SETUP_LAUNCHER` | Verify the existing receipt and both launcher commands. Choose a compatible interpreter. |
| `E_SETUP_LAUNCHER_REVIEW` | Review the current and replacement wheel digests before approving the upgrade. |
| `E_SETUP_LAUNCHER_RECOVERY` | Preserve both environments and follow the launcher recovery steps above. |
| `E_SETUP_BUSY`, `E_SETUP_INSTALL`, `E_SETUP_ROLLBACK` | Wait for concurrent checks, review the package and verify the prior installation. |

# Open a CAD project offline

This preview contains the CAD for AI desktop application. It needs a local installation of
`cad-for-ai` with the browser viewer already built. The desktop app uses that installation for
geometry, supported file formats and the interface. It does not install software or download updates.

1. Extract the entire archive into one folder. Keep the executable beside its resources.
2. Launch **CAD for AI**. On the first screen choose **Choose Engine**. Select your existing
   `cadforai.exe` on Windows or `cadforai` on macOS and Linux. In a virtual environment these
   are under `Scripts` and `bin`, respectively. For a managed installation, use the stable
   executable in `desktop/launcher/venv/Scripts` or `desktop/launcher/venv/bin`.
3. Review the full path before choosing **Test and pair**. Only use an executable you trust.
   Pairing runs it once with a temporary model. If the check fails, choose **Choose Another Engine**
   to retry. The app keeps the previous pairing until a replacement succeeds.
4. Choose a project directory or use **File → Open Model** to inspect a file without sharing
   notes. Use **File → Choose Engine** to change the pairing.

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
- **Connection lost.** Choose **File → Retry**. This creates a fresh session.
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

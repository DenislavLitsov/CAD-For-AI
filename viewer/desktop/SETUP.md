# Open a CAD project offline

This preview contains the CAD for AI desktop application. It needs a local installation of
`cad-for-ai` with the browser viewer already built. The desktop app uses that installation for
geometry, supported file formats and the interface. It does not install software or download updates.

1. Extract the entire archive into one folder. Keep the executable beside its resources.
2. Launch **CAD for AI**. Choose your existing `cadforai.exe` on Windows or `cadforai` on macOS
   and Linux. In a virtual environment these are under `Scripts` and `bin`, respectively.
3. Review the full path before choosing **Test and pair**. Only use an executable you trust.
   Pairing runs it once with a temporary model. Your previous choice stays in place if this fails.
4. Choose a project directory or use **File → Open Model** to inspect a file without sharing
   notes. Use **File → Choose Engine** to change the pairing.

## Diagnose a problem

- **Engine missing or changed.** Check the installation's `cadforai --version` in a terminal.
  Use **File → Choose Engine** to reselect a moved or upgraded installation. An absolute
  `CADFORAI_COMMAND` overrides the saved path until that environment variable is removed.
- **Viewer assets unavailable.** A source checkout must have a successful web build before
  pairing. Verify `cadforai view --no-open` in a project folder. Use an installation containing
  the web interface and desktop protocol 1.
- **Engine check failed.** Check that the selected installation can read STL and that localhost
  is accessible. Use the desktop executable's `--check-engine` switch for an offline check.
  Exit code 0 means the engine loaded a temporary model, 3 means the check failed.
- **Connection lost.** Choose **File → Retry**. This creates a fresh session.
- **STEP or IGES unavailable.** Check that your engine includes the optional B-rep dependencies.
- **Unable to start.** This local preview is unsigned. Your OS may prevent it from running.
  The Linux app needs a working Chromium sandbox. If blocked by policy, ask your administrator
  or use the browser viewer from your trusted installation. Do not disable system protection.

Pairing stores an absolute executable path and its checksum in `engine.json` in the desktop app's
per-user data directory. It does not modify CAD projects or other applications. A checksum detects
a changed launcher file. It cannot verify the publisher or the rest of the Python environment.

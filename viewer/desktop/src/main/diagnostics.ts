/** These messages cross process boundaries. Never include a path, login link or exception text. */
const fixes = {
  E_CLIENT_MCP_MISSING: [
    "This engine needs the MCP package",
    "Use a complete offline kit or install the MCP extra in the selected CAD environment. Then run Test local MCP again.",
  ],
  E_CLIENT_MCP_LOAD: [
    "The MCP package is installed but could not load",
    "Repair the selected engine from a verified offline kit or update its MCP dependencies. Then run Test local MCP again.",
  ],
  E_CLIENT_TEST: [
    "The local MCP check did not verify the sample",
    "Check the selected engine. Use a current kit with MCP support. This test leaves AI client settings unchanged.",
  ],
  E_SLICER_FILE: [
    "This file is not a supported local slicer",
    "Choose a regular application file on a local disk. On Windows choose orca-slicer.exe or prusa-slicer-console.exe.",
  ],
  E_SLICER_SETTINGS: [
    "The selected program or setting changed",
    "Refresh Local slicers and choose a trusted executable again. A launch environment override takes precedence.",
  ],
  E_SLICER_PROBE: [
    "The slicer could not confirm a version",
    "Check that the complete application is installed and use a current CAD engine. Existing choices have been kept.",
  ],
  E_FOLDER_REVIEW: [
    "This folder could not be reviewed",
    "Open a writable project with a current engine. Wait for any changes to finish and review that same folder again.",
  ],
  E_CLIENT_SETTINGS: [
    "Could not verify the AI connection",
    "Check the selected client and CAD engine. Review settings in that client if the entry is unfamiliar. Try again after restarting the client.",
  ],
  E_CLIENT_REVIEW: [
    "The settings changed or require a different review",
    "Refresh the client and review the current entry. Keep unrelated entries and custom commands in your own settings file.",
  ],
  E_CLIENT_OPEN: [
    "The client could not open this setup method",
    "Check the app is installed or use Copy settings instead. For Claude Desktop file changes, quit the client first.",
  ],
  E_SETUP_MANIFEST: [
    "The offline package could not be verified",
    "Use a complete local wheelhouse with its original cadforai-install.json. Confirm the SHA-256 digest with the package provider.",
  ],
  E_SETUP_PLATFORM: [
    "This package needs a different Python or platform",
    "Check the package requirements. Choose a matching local Python installation with venv and ensurepip and the same CPU and Python build as the wheels.",
  ],
  E_SETUP_DISK: [
    "There is too little space for this installation",
    "Free at least 2 GB plus the size of the offline package on the destination drive.",
  ],
  E_SETUP_LAUNCHER: [
    "The stable launcher could not be prepared",
    "Check the installed launcher receipt and command files. Choose a trusted Python installation with venv and ensurepip.",
  ],
  E_SETUP_LAUNCHER_REVIEW: [
    "The package changes the stable launcher",
    "Review both launcher checksums and explicitly approve the change in Setup and Recovery.",
  ],
  E_SETUP_LAUNCHER_RECOVERY: [
    "The previous launcher could not be fully restored",
    "Stop all CAD processes. Preserve the launcher and launcher-backup folders. Follow the desktop recovery guide before retrying.",
  ],
  E_SETUP_BUSY: ["An engine change is already running", "Wait for the current installation or rollback to finish."],
  E_SETUP_CLEANUP: [
    "Older installations could not be verified",
    "Close clients and project windows. Check the managed launcher and both active and rollback versions before reviewing older engines.",
  ],
  E_SETUP_INSTALL: [
    "The offline engine did not finish setup",
    "Check the complete wheel set, storage and Python version. Retry when other CAD work finishes. A failed engine check leaves the previous version selected.",
  ],
  E_SETUP_ROLLBACK: [
    "The previous engine could not be restored",
    "Rollback needs an intact previous version that passes its viewer check. Install a reviewed newer kit or choose an existing engine.",
  ],
  E_SETUP_REPAIR: [
    "The selected engine could not be repaired",
    "Use the same version and launcher as the managed installation. Repair requires launcher 0.1.2 or newer and the original ownership receipt. Close all CAD processes and check the package again.",
  ],
  E_SETUP_REPAIR_OPEN: [
    "A project window is still open",
    "Close all project windows and AI clients using this engine before repair. Leave Projects open.",
  ],
  E_SETUP_REPAIR_RECOVERY: [
    "An interrupted engine repair needs attention",
    "Stop all CAD processes. Preserve engine/.repair.json and all repair backups. Follow the recovery instructions in the desktop setup guide.",
  ],
  E_ENGINE_RESTART: [
    "The local engine repeatedly closed",
    "Choose Retry to reconnect, or open Projects to check or restore the engine.",
  ],
  E_ENGINE_BLOCKED: [
    "System policy blocked the CAD engine",
    "Use a build permitted by your administrator. Leave system protections enabled.",
  ],
  E_PAIR_MISSING: [
    "Choose a local CAD engine",
    "Choose an installed engine or use a verified offline package. Both options leave other applications unchanged.",
  ],
  E_PAIR_INVALID: [
    "The saved pairing is unreadable",
    "Select your installed engine again. A successful test replaces the saved pairing.",
  ],
  E_PAIR_CHANGED: [
    "The saved CAD launcher changed",
    "Check that the upgrade was intentional before selecting the executable again.",
  ],
  E_ENGINE_MISSING: [
    "The CAD engine could not be found",
    "Choose the executable from your installed Python environment. If it moved, select the new location.",
  ],
  E_ENGINE_OVERRIDE: [
    "CADFORAI_COMMAND is unavailable",
    "Provide the absolute path of a trusted installed executable, or remove the override and restart to select one.",
  ],
  E_ENGINE_ACCESS: [
    "The CAD launcher cannot run",
    "Check file permissions and system policy. Use a package permitted by your administrator.",
  ],
  E_ENGINE_START: [
    "The CAD engine could not start",
    "Verify cadforai --version in the selected installation. For a managed launcher, check its engine/current.json or choose the installed engine directly.",
  ],
  E_ENGINE_TIMEOUT: [
    "The CAD engine did not respond in time",
    "Retry after other CAD operations finish. Run cadforai view --self-test to check the installation.",
  ],
  E_ENGINE_PROTOCOL: [
    "Invalid CAD engine startup record",
    "Choose a CAD for AI installation supporting desktop protocol 1.",
  ],
  E_ENGINE_UI: [
    "This installation has no viewer interface",
    "Use an installation with built viewer assets. For a source checkout, build viewer/web first.",
  ],
  E_ENGINE_CONNECT: [
    "The local viewer did not answer",
    "Check that the system permits local loopback connections to the CAD engine. Then retry.",
  ],
  E_ENGINE_STL: [
    "The temporary STL test failed",
    "Run cadforai view --self-test to check the geometry dependencies in this installation.",
  ],
  E_PAIR_WRITE: [
    "The desktop pairing could not be saved",
    "Check space and write access in the desktop app’s data directory, then try again.",
  ],
  E_PROJECT_OPEN: [
    "This project could not be opened",
    "Check that the folder or supported model file is available. Use File → Open Folder or File → Open Model to choose another.",
  ],
} as const;

export class EngineError extends Error {
  constructor(public readonly code: keyof typeof fixes) {
    super(fixes[code][0]);
  }
}

export function diagnostic(error: unknown) {
  const code = error instanceof EngineError ? error.code : "E_ENGINE_START";
  const [msg, fix] = fixes[code];
  return { code, msg, fix };
}

/** Only accept the known dependency classification. Never repeat a subprocess diagnostic. */
export function mcpCheckError(error: unknown) {
  const { code, stdout } = (error ?? {}) as { code?: number; stdout?: unknown };
  if (code === 4) {
    try {
      const report = typeof stdout === "string" ? JSON.parse(stdout) : undefined;
      if (
        report?.ok === false &&
        report.step === "dependencies" &&
        report.dependency === "import_failed" &&
        report.error?.code === "E_DEP_MISSING"
      )
        return new EngineError("E_CLIENT_MCP_LOAD");
    } catch {
      // Older engines only indicate a dependency problem by exit status.
    }
    return new EngineError("E_CLIENT_MCP_MISSING");
  }
  return new EngineError(code === 6 ? "E_ENGINE_TIMEOUT" : "E_CLIENT_TEST");
}

export function engineFileError(err: unknown) {
  const code = (err as NodeJS.ErrnoException)?.code;
  if ([577, 4551].includes(Math.abs(Number((err as NodeJS.ErrnoException)?.errno))))
    return new EngineError("E_ENGINE_BLOCKED");
  if (code === "ENOENT" || code === "ENOTDIR") return new EngineError("E_ENGINE_MISSING");
  if (code === "EPERM" || code === "EACCES") return new EngineError("E_ENGINE_ACCESS");
  return new EngineError("E_ENGINE_START");
}

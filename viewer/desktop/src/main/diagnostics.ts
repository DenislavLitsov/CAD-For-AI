/** These messages cross process boundaries. Never include a path, login link or exception text. */
const fixes = {
  E_PAIR_MISSING: [
    "Choose a local CAD engine",
    "The desktop viewer needs an existing CAD for AI installation. It can connect offline without changing other apps.",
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

export function engineFileError(err: unknown) {
  const code = (err as NodeJS.ErrnoException)?.code;
  if (code === "ENOENT" || code === "ENOTDIR") return new EngineError("E_ENGINE_MISSING");
  if (code === "EPERM" || code === "EACCES") return new EngineError("E_ENGINE_ACCESS");
  return new EngineError("E_ENGINE_START");
}

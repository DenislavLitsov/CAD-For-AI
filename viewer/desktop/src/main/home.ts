/** The packaged picker has a dedicated ephemeral session and a narrow, origin-checked bridge. */
import { BrowserWindow, ipcMain, screen, session } from "electron";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { randomUUID } from "node:crypto";
import { guardWindow } from "./security";
import { diagnostic } from "./diagnostics";
import { connectionActions } from "./connections";
import { windowSize } from "./windowSize";

const origin = "cadforai://shell/";
export const homeUrl = origin + "projects";
const pages = new Map([
  [homeUrl, ["index.html", "text/html"]],
  [origin + "home.js", ["home.js", "text/javascript"]],
  [origin + "home.css", ["home.css", "text/css"]],
]);
const actions = new Set([
  ...connectionActions,
  "state",
  "choose-engine",
  "check-engine",
  "folder",
  "file",
  "sample",
  "create",
  "recent",
  "choose-kit",
  "choose-python",
  "choose-slicer",
  "forget-slicer",
  "slicers",
  "inspect-kit",
  "archive-engine",
  "restore-archived",
  "repair",
  "install",
  "rollback",
  "copy-diagnostics",
  "retry",
]);
let picker: BrowserWindow | undefined;
let busy = false;
export function tell(kind: "progress" | "refresh" | "new" | "engine", text = "") {
  if (picker && !picker.isDestroyed()) picker.webContents.send("cad:notice", kind, text);
}

export function registerHome(run: (action: string, value: string) => Promise<unknown>) {
  ipcMain.handle("cad:home", async (event, action, value) => {
    const source = picker?.webContents;
    if (
      !source ||
      source.isDestroyed() ||
      event.sender !== source ||
      event.senderFrame !== source.mainFrame ||
      event.senderFrame.url !== homeUrl ||
      typeof action !== "string" ||
      !actions.has(action) ||
      typeof value !== "string" ||
      value.length > 128 ||
      value.includes("\0")
    )
      return { ok: false, message: "Invalid request." };
    if (busy && action !== "state") return { ok: false, message: "An operation is already in progress." };
    if (action !== "state") busy = true;
    try {
      return { ok: true, value: await run(action, value) };
    } catch (error) {
      const issue = diagnostic(error);
      return { ok: false, code: issue.code, message: issue.msg + ". " + issue.fix + " (" + issue.code + ")" };
    } finally {
      if (action !== "state") busy = false;
    }
  });
}

export function showHome(panel: "new" | "engine" | "refresh" = "refresh") {
  if (picker && !picker.isDestroyed()) {
    if (picker.isMinimized()) picker.restore();
    picker.show();
    picker.focus();
    tell(panel);
    return;
  }
  const local = session.fromPartition("cadforai-home-" + randomUUID(), { cache: false });
  local.setPermissionCheckHandler(() => false);
  local.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  local.on("will-download", (event) => event.preventDefault());
  local.webRequest.onBeforeRequest((request, done) => done({ cancel: !pages.has(request.url) }));
  local.protocol.handle("cadforai", (request) => {
    const route = pages.get(request.url);
    if (!route || request.method !== "GET") return new Response(null, { status: 404 });
    const [file, mime] = route;
    return new Response(readFileSync(join(__dirname, "../../pages", file), "utf8"), {
      headers: {
        "Content-Type": mime + ";charset=utf-8",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy":
          "default-src 'none'; style-src 'self'; script-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
      },
    });
  });
  const window = (picker = new BrowserWindow({
    title: "CAD for AI · Projects",
    ...windowSize("projects", screen.getPrimaryDisplay().workAreaSize),
    backgroundColor: "#f6f7fb",
    webPreferences: {
      session: local,
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      devTools: false,
      preload: join(__dirname, "../preload/home.js"),
    },
  }));
  guardWindow(window.webContents);
  window.on("close", (event) => {
    if (busy) {
      event.preventDefault();
      tell("progress", "Please wait for the current operation to finish before closing Projects.");
    }
  });
  window.once("closed", () => {
    if (picker === window) picker = undefined;
    local.protocol.unhandle("cadforai");
  });
  window.on("focus", () => {
    if (!busy) tell("refresh");
  });
  void window
    .loadURL(homeUrl)
    .then(() => tell(panel))
    .catch(() => window.close());
}

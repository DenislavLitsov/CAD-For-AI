import { app, BrowserWindow, dialog, Menu, protocol, session } from "electron";
import { randomUUID } from "node:crypto";
import { realpathSync, writeSync } from "node:fs";
import { isAbsolute, resolve } from "node:path";
import { setTimeout as pause } from "node:timers/promises";
import { start } from "./engine";
import { failed, guardSession, guardWindow, starting } from "./security";
import { checkEngine, expectedName, guidance, pair, selected } from "./setup";
import { diagnostic } from "./diagnostics";

app.enableSandbox();
protocol.registerSchemesAsPrivileged([{ scheme: "cadforai", privileges: { standard: true, secure: true } }]);

const projects = new Map<string, { window: BrowserWindow; retry: () => void }>();
const pending = new Set<Promise<void>>();
const extensions = ["stl", "step", "stp", "brep", "iges", "igs", "3mf", "ply", "off", "dxf", "xyz", "pts"];
const current = () => selected(app.getPath("userData"), !app.isPackaged);
let pairing = false;
let checking = false;

async function chooseEngine(reason?: unknown): Promise<boolean> {
  if (pairing) return false;
  if (process.env.CADFORAI_COMMAND !== undefined) {
    await dialog.showMessageBox({
      message: reason ? diagnostic(reason).msg : "An engine path was supplied through CADFORAI_COMMAND",
      detail: "Check that path or remove the environment variable and restart the app to choose another engine.",
    });
    return false;
  }
  pairing = true;
  try {
    if (reason) {
      const start = await dialog.showMessageBox({
        ...guidance(reason),
        type: "info",
        buttons: ["Cancel", "Choose Engine…"],
        cancelId: 0,
        defaultId: 1,
      });
      if (start.response !== 1) return false;
    }
    for (;;) {
      const selection = await dialog.showOpenDialog({
        title: "Choose your installed " + expectedName,
        properties: ["openFile"],
        filters: process.platform === "win32" ? [{ name: "CAD engine", extensions: ["exe"] }] : undefined,
      });
      if (selection.canceled) return false;
      const file = selection.filePaths[0];
      const consent = await dialog.showMessageBox({
        type: "question",
        buttons: ["Cancel", "Test and pair"],
        defaultId: 0,
        cancelId: 0,
        message: "Run this installed engine?",
        detail:
          file +
          "\n\nOnly choose an executable you trust. This test opens a temporary model offline. On success, the app remembers this path and reconnects open projects.",
      });
      if (consent.response !== 1) return false;
      try {
        await pair(app.getPath("userData"), file);
      } catch (error) {
        const issue = diagnostic(error);
        const retry = await dialog.showMessageBox({
          type: "error",
          message: issue.msg,
          detail: issue.fix + "\n\nYour previous choice was kept.\n" + issue.code,
          buttons: ["Cancel", "Choose Another Engine…"],
          cancelId: 0,
          defaultId: 1,
        });
        if (retry.response === 1) continue;
        return false;
      }
      for (const project of projects.values()) project.retry();
      return true;
    }
  } finally {
    pairing = false;
  }
}

async function check(showDialog: boolean) {
  if (checking) return;
  checking = true;
  try {
    const report = await Promise.resolve()
      .then(() => checkEngine(current()))
      .then(
        (engine) => ({ ok: true as const, engine, protocol: 1 }),
        (error) => ({ ok: false as const, error: diagnostic(error) }),
      );
    const message = report.ok ? "The local CAD engine is ready" : report.error.msg;
    const detail = report.ok
      ? "Version " + report.engine + " opened a temporary STL and exported all four triangles offline."
      : report.error.fix + "\n\n" + report.error.code;
    if (showDialog) {
      await dialog.showMessageBox({ type: report.ok ? "info" : "error", message, detail });
    } else {
      // The GUI binary can have no console handles. Preserve the exit status in that case.
      try {
        writeSync(1, (process.argv.includes("--json") ? JSON.stringify(report) : message + "\n" + detail) + "\n");
      } catch {
        /* no attached terminal */
      }
      app.exit(report.ok ? 0 : 3);
    }
  } finally {
    checking = false;
  }
}

function open(target: string) {
  if (!isAbsolute(target)) return;
  let key = target;
  try {
    key = realpathSync.native(target);
  } catch {
    // Let the window show a recoverable error for missing folders.
  }
  const existing = projects.get(key);
  if (existing) {
    if (existing.window.isMinimized()) existing.window.restore();
    existing.window.focus();
    return;
  }

  let origin: string | null = null;
  let engine: ReturnType<typeof start> | undefined;
  let generation = 0;
  const local = session.fromPartition("cadforai-" + randomUUID(), { cache: false });
  let issue: unknown;
  guardSession(
    local,
    () => origin,
    () => issue,
  );
  const win = new BrowserWindow({
    title: "CAD for AI",
    width: 1400,
    height: 900,
    minWidth: 700,
    minHeight: 540,
    backgroundColor: "#f3f5f8",
    webPreferences: {
      session: local,
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      nodeIntegrationInWorker: false,
      webviewTag: false,
      webSecurity: true,
      devTools: false,
    },
  });
  guardWindow(win.webContents);

  async function connect() {
    const attempt = ++generation;
    const active = () => attempt === generation && !win.isDestroyed();
    origin = null;
    issue = undefined;
    await engine?.stop();
    let crashes: number[] = [];
    while (active()) {
      await win.loadURL(starting);
      if (!active()) return;
      const child = start(key, app.getPath("userData"), current());
      engine = child;
      pending.add(child.closed);
      void child.closed.then(() => pending.delete(child.closed));
      try {
        const link = await child.ready;
        if (!active()) return;
        origin = link.origin;
        await win.loadURL(link.href);
        await child.closed;
      } finally {
        await child.stop();
      }
      if (!active()) return;
      origin = null;
      crashes = crashes.filter((time) => Date.now() - time < 60000);
      if (crashes.length >= 3) break;
      crashes.push(Date.now());
      await pause(500 * 2 ** (crashes.length - 1));
    }
    if (active()) await win.loadURL(failed);
  }

  const retry = () => {
    const attempt = generation + 1;
    void connect().catch((error) => {
      if (generation === attempt && !win.isDestroyed()) {
        origin = null;
        issue = error;
        void win.loadURL(failed).catch(() => win.close());
      }
    });
  };
  projects.set(key, { window: win, retry });
  win.once("closed", () => {
    ++generation;
    origin = null;
    projects.delete(key);
    void engine?.stop();
    local.protocol.unhandle("cadforai");
  });
  retry();
}

async function choose(folder: boolean) {
  const result = await dialog.showOpenDialog(
    folder
      ? {
          title: "Open CAD project",
          properties: ["openDirectory"],
        }
      : {
          title: "Open model",
          properties: ["openFile"],
          filters: [{ name: "CAD models", extensions }],
        },
  );
  if (!result.canceled) open(result.filePaths[0]);
  else if (!projects.size) app.quit();
}

function menu() {
  const template: Electron.MenuItemConstructorOptions[] = [
    {
      label: "File",
      submenu: [
        { label: "Open Folder…", accelerator: "CmdOrCtrl+Shift+O", click: () => void choose(true) },
        { label: "Open Model…", accelerator: "CmdOrCtrl+O", click: () => void choose(false) },
        { id: "choose-engine", label: "Choose Engine…", click: () => void chooseEngine() },
        { id: "check-engine", label: "Check Engine", click: () => void check(true) },
        {
          id: "retry",
          label: "Retry",
          accelerator: "CmdOrCtrl+R",
          click: () => {
            for (const { window, retry } of projects.values()) {
              if (window === BrowserWindow.getFocusedWindow()) retry();
            }
          },
        },
        { type: "separator" },
        { role: "close" },
        { role: "quit" },
      ],
    },
    { role: "editMenu" },
    {
      label: "View",
      submenu: [{ role: "resetZoom" }, { role: "zoomIn" }, { role: "zoomOut" }, { role: "togglefullscreen" }],
    },
  ];
  if (process.platform === "darwin") template.unshift({ role: "appMenu" });
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// Electron accepts switches before the application directory as well as after it.
const paths = process.argv.slice(1).filter((word) => !word.startsWith("-"));
const arg = paths[process.defaultApp ? 1 : 0];
const target = arg ? resolve(arg) : null;
if (process.argv.includes("--check-engine")) {
  // This short-lived process never opens a renderer. Avoid racing a previous
  // check's Chromium shader cache on Windows when agents repeat the probe.
  app.disableHardwareAcceleration();
  app.commandLine.appendSwitch("disable-gpu-shader-disk-cache");
  void app.whenReady().then(() => check(false));
} else if (!app.requestSingleInstanceLock({ target })) {
  app.quit();
} else {
  let openFile: string | null = null;
  app.on("open-file", (event, file) => {
    event.preventDefault();
    if (app.isReady()) open(file);
    else openFile = file;
  });
  app.on("second-instance", (_event, _args, _cwd, data) => {
    const requested = (data as { target?: unknown })?.target;
    if (typeof requested === "string") open(requested);
    else void choose(true);
  });
  app.on("window-all-closed", () => app.quit());
  app.once("will-quit", (event) => {
    if (!pending.size) return;
    event.preventDefault();
    void Promise.allSettled(pending).then(() => app.quit());
  });
  void app.whenReady().then(async () => {
    menu();
    try {
      current();
    } catch (error) {
      if (!(await chooseEngine(error))) {
        app.quit();
        return;
      }
    }
    const path = openFile ?? target;
    if (path) open(path);
    else void choose(true);
  });
}

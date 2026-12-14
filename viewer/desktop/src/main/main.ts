import { app, BrowserWindow, dialog, Menu, protocol, session } from "electron";
import { randomUUID } from "node:crypto";
import { realpathSync } from "node:fs";
import { isAbsolute, resolve } from "node:path";
import { setTimeout as pause } from "node:timers/promises";
import { start } from "./engine";
import { failed, guardSession, guardWindow, starting } from "./security";

app.enableSandbox();
protocol.registerSchemesAsPrivileged([{ scheme: "cadforai", privileges: { standard: true, secure: true } }]);

const projects = new Map<string, { window: BrowserWindow; retry: () => void }>();
const pending = new Set<Promise<void>>();
const extensions = ["stl", "step", "stp", "brep", "iges", "igs", "3mf", "ply", "off", "dxf", "xyz", "pts"];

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
  guardSession(local, () => origin);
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
    await engine?.stop();
    let crashes: number[] = [];
    while (active()) {
      await win.loadURL(starting);
      if (!active()) return;
      const child = start(key, app.getPath("userData"));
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
    void connect().catch(() => {
      if (generation === attempt && !win.isDestroyed()) {
        origin = null;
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
if (!app.requestSingleInstanceLock({ target })) {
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
  void app.whenReady().then(() => {
    menu();
    const path = openFile ?? target;
    if (path) open(path);
    else void choose(true);
  });
}

import { app, BrowserWindow, clipboard, dialog, Menu, protocol, screen, session } from "electron";
import { randomUUID } from "node:crypto";
import { existsSync, readFileSync, realpathSync, writeSync } from "node:fs";
import { isAbsolute, resolve } from "node:path";
import { setTimeout as pause } from "node:timers/promises";
import { start, environment, projectArgs, projects as recentProjects, restartDelay, type Target } from "./engine";
import { slicerAction, slicerDetails } from "./slicers";
import { failed, guardSession, guardWindow, starting } from "./security";
import { checkEngine, expectedName, guidance, pair, selected } from "./setup";
import { diagnostic, EngineError } from "./diagnostics";
import { registerHome, showHome, tell } from "./home";
import { connectionActions, connectAction } from "./connections";
import { windowSize } from "./windowSize";
import {
  changeEngine,
  inspectKit,
  olderEngines,
  launcherReview,
  paths as managedPaths,
  readKit,
  repairEngine,
  type Installation,
} from "./offline";

app.enableSandbox();
protocol.registerSchemesAsPrivileged([{ scheme: "cadforai", privileges: { standard: true, secure: true } }]);

const projects = new Map<string, { window: BrowserWindow; retry: () => void; trust: () => Promise<void> }>();
const pending = new Set<Promise<void>>();
const extensions = [
  "stl",
  "step",
  "stp",
  "brep",
  "iges",
  "igs",
  "3mf",
  "ply",
  "off",
  "dxf",
  "xyz",
  "pts",
  "obj",
  "glb",
  "gltf",
];
const current = () => selected(app.getPath("userData"), !app.isPackaged);
let pairing = false;
let checking = false;
let installing = false;
let repairing = false;
let afterSetup: string | null = null;
let kit = "";
let python = "";
let suggestedPython: string | undefined;
// Diagnostics can outlive a project or setup dialog. Keep only the public code.
let lastIssue: EngineError["code"] | undefined;

function openDeferred() {
  const path = afterSetup;
  afterSetup = null;
  if (path) open(path);
}

async function chooseEngine(reason?: unknown): Promise<boolean> {
  if (pairing || installing) return false;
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
        lastIssue = issue.code;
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
      lastIssue = undefined;
      for (const project of projects.values()) project.retry();
      openDeferred();
      tell("refresh");
      return true;
    }
  } finally {
    pairing = false;
  }
}

async function check(showDialog: boolean) {
  if (checking || installing) return;
  checking = true;
  try {
    const report = await Promise.resolve()
      .then(() => checkEngine(current()))
      .then(
        (engine) => ({ ok: true as const, engine, protocol: 1 }),
        (error) => ({ ok: false as const, error: diagnostic(error) }),
      );
    lastIssue = report.ok ? undefined : report.error.code;
    const message = report.ok ? "The local CAD engine is ready" : report.error.msg;
    const detail = report.ok
      ? "Version " + report.engine + " opened a temporary STL and exported all four triangles offline."
      : report.error.fix + "\n\n" + report.error.code;
    if (showDialog) {
      await dialog.showMessageBox({
        type: report.ok ? "info" : "error",
        message,
        detail,
      });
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

function identity(path: string) {
  try {
    return realpathSync.native(path);
  } catch {
    return path;
  }
}

function open(target: Target) {
  if (typeof target === "string" && !isAbsolute(target)) return;
  if (repairing) {
    if (typeof target === "string") afterSetup = target;
    tell("progress", "Wait for engine repair to finish before opening a project.");
    return;
  }
  projectArgs(target);
  let key = typeof target === "string" ? identity(target) : randomUUID();
  const existing = projects.get(key);
  if (existing) {
    if (existing.window.isMinimized()) existing.window.restore();
    existing.window.focus();
    return;
  }

  let origin: string | null = null;
  let engine: ReturnType<typeof start> | undefined;
  // Only a native menu command can ask the pinned child to change its folder's trust.
  async function trust() {
    const selected = engine;
    if (!selected || !origin) throw new EngineError("E_FOLDER_REVIEW");
    const review = await selected.trust();
    if (engine !== selected || !review.path || !review.approval || identity(review.path) !== key)
      throw new EngineError("E_FOLDER_REVIEW");
    if (review.trusted && !review.exact) {
      await dialog.showMessageBox(win, {
        type: "info",
        message: "A parent folder is already trusted",
        detail: review.path + "\n\nReview the trusted parent folder to change access for all its descendants.",
      });
      return;
    }
    const enabling = !review.exact;
    const answer = await dialog.showMessageBox(win, {
      type: "warning",
      message: enabling ? "Trust this folder and its subfolders?" : "Remove trust for this folder?",
      detail:
        review.path +
        "\n\n" +
        (enabling
          ? "Local plugins, scripts and configured tools can run with your permissions where the AI client allows them. This also applies to files added later. Trust only code you have reviewed."
          : "Following clients will restrict project code again unless an ancestor is trusted. Client-specific settings stay unchanged.") +
        "\n\nProject settings and plugin files flagged for review: " +
        review.settings,
      buttons: ["Cancel", enabling ? "Trust folder" : "Remove trust"],
      cancelId: 0,
      defaultId: 0,
      noLink: true,
    });
    if (answer.response !== 1) return;
    if (engine !== selected || win.isDestroyed()) throw new EngineError("E_FOLDER_REVIEW");
    const result = await selected.trust({ approval: review.approval, trust: enabling });
    await dialog.showMessageBox(win, {
      type: "info",
      message: result.trusted ? (enabling ? "Folder trusted" : "A parent still grants trust") : "Folder trust removed",
      detail: review.path + "\n\nFollowing clients check this setting on their next call.",
    });
  }
  let generation = 0;
  const local = session.fromPartition("cadforai-" + randomUUID(), {
    cache: false,
  });
  let issue: unknown;
  guardSession(
    local,
    () => origin,
    () => issue,
  );
  const win = new BrowserWindow({
    title: "CAD for AI",
    ...windowSize("model", screen.getPrimaryDisplay().workAreaSize),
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
    const crashes: number[] = [];
    while (active()) {
      await win.loadURL(starting);
      if (!active()) return;
      const child = start(target, app.getPath("userData"), current());
      engine = child;
      pending.add(child.closed);
      void child.closed.then(() => pending.delete(child.closed));
      try {
        const link = await child.ready;
        if (!active()) return;
        if (child.project) {
          const canonical = identity(child.project);
          const previous = projects.get(canonical);
          if (previous && previous.window !== win) {
            win.close();
            open(canonical);
            return;
          }
          projects.delete(key);
          key = target = canonical;
          projects.set(key, { window: win, retry, trust });
        }
        origin = link.origin;
        await win.loadURL(link.href);
        tell("refresh");
        await child.closed;
      } finally {
        await child.stop();
      }
      if (!active()) return;
      origin = null;
      const delay = restartDelay(crashes);
      if (delay === undefined) break;
      await pause(delay);
    }
    if (active()) throw new EngineError("E_ENGINE_RESTART");
  }

  const retry = () => {
    const attempt = generation + 1;
    void connect().catch((error) => {
      if (generation === attempt && !win.isDestroyed()) {
        origin = null;
        lastIssue = diagnostic(error).code;
        issue = error;
        void win.loadURL(failed).catch(() => win.close());
      }
    });
  };
  projects.set(key, { window: win, retry, trust });
  win.webContents.on("render-process-gone", (_event, details) => {
    if (details.reason !== "clean-exit" && !win.isDestroyed()) void engine?.stop();
  });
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
}

function recordedVersion(data: string, field: "version" | "previous" = "previous") {
  try {
    const record = JSON.parse(readFileSync(resolve(managedPaths(data).root, "engine", "current.json"), "utf8"));
    if (typeof record[field] === "string" && /^[0-9][0-9a-z+.]{1,95}$/.test(record[field])) return record[field];
  } catch {
    /* No earlier engine has been installed. */
  }
  return "";
}

async function manage(install: Installation | null) {
  if (installing || pairing || checking) throw new EngineError("E_SETUP_BUSY");
  installing = true;
  try {
    const result = await changeEngine(app.getPath("userData"), install, (text) => tell("progress", text));
    lastIssue = undefined;
    return result;
  } finally {
    installing = false;
  }
}

async function homeAction(action: string, value: string) {
  const data = app.getPath("userData");
  const managed = existsSync(managedPaths(data).receipt);
  const override = process.env.CADFORAI_COMMAND !== undefined;
  if(action==="slicers") return slicerDetails(data,environment());
  if(action==="choose-slicer"||action==="forget-slicer"){
    if(installing||checking||pairing)throw new EngineError("E_SETUP_BUSY");
    return slicerAction(data,environment(),current,value,action==="forget-slicer");
  }
  if (connectionActions.has(action)) {
    if (installing || pairing || checking) throw new EngineError("E_SETUP_BUSY");
    return connectAction(action, value, data, current);
  }
  if (action === "archive-engine" || action === "restore-archived") {
    if (!managed || override || current() !== managedPaths(data).command) throw new EngineError("E_SETUP_CLEANUP");
    if (installing || pairing || checking) throw new EngineError("E_SETUP_BUSY");
    if (projects.size) throw new EngineError("E_SETUP_REPAIR_OPEN");
    const restore = action === "restore-archived";
    installing = repairing = true;
    try {
      return await olderEngines(data, restore, value, async (item) => {
        const answer = await dialog.showMessageBox({
          type: "question",
          message: (restore ? "Restore archived engine " : "Archive older engine ") + item.version + "?",
          detail:
            "Close AI clients first. This moves a verified installation within private app storage. It does not activate the engine, free disk space or change the current and rollback versions.\n\n" +
            item.files +
            " files · " +
            Math.ceil(item.bytes / 2 ** 20) +
            " MiB",
          buttons: ["Cancel", restore ? "Restore archived engine" : "Archive engine"],
          cancelId: 0,
          defaultId: 0,
        });
        return answer.response === 1 && !projects.size && current() === managedPaths(data).command;
      });
    } finally {
      installing = repairing = false;
    }
  }
  if (action === "state") {
    const state = {
      release: app.getVersion(),
      ready: false,
      create: false,
      connection: "",
      kit,
      python,
      managed,
      canArchive: false,
      override,
      retry: projects.size > 0,
      rollback: managed ? recordedVersion(data) : "",
      items: [] as Awaited<ReturnType<typeof recentProjects>>["items"],
      projectsDir: "",
    };
    try {
      const file = current();
      state.ready = true;
      state.canArchive = managed && !override && file === managedPaths(data).command && !!state.rollback;
      state.connection = override
        ? "Using CADFORAI_COMMAND. Remove this override and restart to change the pairing."
        : (file === managedPaths(data).command ? "Managed installation · " : "Paired engine · ") + file;
      try {
        Object.assign(state, await recentProjects(data, file));
        state.create = true;
      } catch {
        /* Old or unavailable engines can still be checked or replaced. */
      }
    } catch (error) {
      const problem = diagnostic(error);
      state.connection = problem.msg + ". " + problem.fix;
    }
    return state;
  }
  if (action === "folder" || action === "file") return choose(action === "folder");
  if (action === "choose-engine") return (await chooseEngine()) ? "Engine paired." : "";
  if (action === "check-engine") return check(true);
  if (action === "copy-diagnostics") {
    const last = lastIssue ?? "none";
    clipboard.writeText(
      [
        "CAD for AI " + app.getVersion(),
        process.platform + " " + process.arch,
        "Electron " + process.versions.electron,
        "Managed launcher: " + managed,
        "Explicit engine: " + override,
        "Open projects: " + projects.size,
        "Last issue: " + last,
      ].join("\n"),
    );
    return "Diagnostics copied. Project paths and login codes are excluded.";
  }
  if (action === "retry") {
    for (const project of projects.values()) project.retry();
    return "Reconnecting project windows…";
  }
  if (action === "create" || action === "sample" || action === "recent") {
    current();
    open(action === "create" ? { create: value } : action === "sample" ? { sample: true } : { recent: value });
    return "Opening project in a separate window…";
  }
  if (action === "inspect-kit") {
    suggestedPython = undefined;
    const result = await inspectKit(data, kit, value, (text) => tell("progress", text));
    suggestedPython = result.hint;
    let sameVersion = false;
    if (managed && !override && result.launcher === "reuse" && recordedVersion(data, "version") === result.version) {
      try {
        sameVersion = current() === managedPaths(data).command;
      } catch {
        // A missing pairing or modified launcher requires separate recovery.
      }
    }
    return { ...result, sameVersion };
  }
  if (action === "repair") {
    if (override) throw new EngineError("E_ENGINE_OVERRIDE");
    if (!managed || current() !== managedPaths(data).command) throw new EngineError("E_SETUP_REPAIR");
    if (installing || pairing || checking) throw new EngineError("E_SETUP_BUSY");
    if (projects.size) throw new EngineError("E_SETUP_REPAIR_OPEN");
    installing = repairing = true;
    try {
      const result = await repairEngine(
        data,
        kit,
        value,
        async (plan) => {
          const answer = await dialog.showMessageBox({
            type: "question",
            message: "Repair engine " + plan.version + "?",
            detail: [
              plan.changed ? "The installation has changed since setup." : "The files match the original installation.",
              "Keep a backup of " +
                plan.files.toLocaleString() +
                " files (" +
                Math.ceil(plan.bytes / 2 ** 20).toLocaleString() +
                " MiB).",
              plan.previous ? "Keep rollback version " + plan.previous + "." : "There is no earlier rollback version.",
              "",
              "Reinstall from " + kit,
              "SHA-256 " + value,
              "",
              "Close AI clients first. Repair runs trusted package code. It temporarily blocks new sessions and tests the replacement before activation.",
            ].join("\n"),
            buttons: ["Cancel", "Back up and repair"],
            defaultId: 0,
            cancelId: 0,
          });
          return answer.response === 1;
        },
        (text) => tell("progress", text),
      );
      if (!result) return "Repair cancelled. The installed engine is unchanged.";
      lastIssue = undefined;
      repairing = false;
      openDeferred();
      return (
        "Engine " +
        result.engine +
        " repaired and tested. Original preserved under desktop/engine/" +
        result.backup +
        "/original."
      );
    } finally {
      installing = repairing = false;
    }
  }
  if (action === "choose-kit" || action === "choose-python") {
    const folder = action === "choose-kit";
    const selection = await dialog.showOpenDialog({
      title: folder ? "Choose the folder containing cadforai-install.json" : "Choose a trusted Python interpreter",
      properties: folder ? ["openDirectory"] : ["openFile"],
      defaultPath: folder ? undefined : suggestedPython,
    });
    if (!selection.canceled) {
      if (folder) {
        kit = selection.filePaths[0];
        suggestedPython = undefined;
        python = "";
      } else python = selection.filePaths[0];
      return "selected";
    }
    return "";
  }
  if (action !== "install" && action !== "rollback") throw new EngineError("E_SETUP_MANIFEST");
  if (override) throw new EngineError("E_ENGINE_OVERRIDE");
  const install: Installation | null = action === "install" ? { folder: kit, checksum: value, python } : null;
  const info = install ? readKit(kit, value) : null;
  const upgrade = info && (await launcherReview(data, info));
  const version = info?.version || recordedVersion(data);
  if (!version) throw new EngineError("E_SETUP_ROLLBACK");
  if (install && upgrade && !info?.runtime) {
    const interpreter = await dialog.showOpenDialog({
      title: "Choose a trusted Python " + info!.python + " installation for the launcher upgrade",
      properties: ["openFile"],
      defaultPath: suggestedPython,
    });
    if (interpreter.canceled) return "";
    install.python = interpreter.filePaths[0];
  }
  if (install && (!managed || upgrade) && !install.python && !info?.runtime) throw new EngineError("E_SETUP_PLATFORM");
  const review = await dialog.showMessageBox({
    type: "question",
    buttons: ["Cancel", upgrade ? "Upgrade launcher and install" : install ? "Install and test" : "Test and restore"],
    cancelId: 0,
    defaultId: 0,
    message: (install ? "Install engine " : "Restore engine ") + version + "?",
    detail:
      (info
        ? kit +
          "\nPython " +
          info.python +
          " · " +
          (managed && !upgrade
            ? "stable launcher"
            : install?.python ||
              "copy the included Python " +
                info.runtime?.version +
                " into private app storage. Your system Python and PATH stay unchanged.") +
          "\nSHA-256 " +
          value +
          "\n\n"
        : "") +
      (upgrade
        ? "Replace the stable AI launcher and keep the previous environment as a backup?\nCurrent SHA-256 " +
          upgrade.from +
          "\nNew SHA-256 " +
          upgrade.to +
          "\n\n"
        : "") +
      "Run only code you trust. A successful test switches the engine for new windows and future AI sessions. Open projects keep their current engine.",
  });
  if (review.response !== 1) return "";
  if (install && upgrade) install.upgradeFrom = upgrade.from;
  const result = await manage(install);
  openDeferred();
  return "Engine " + result.engine + " is ready. Restart your AI client and reopen existing projects to use it.";
}

function menu() {
  const template: Electron.MenuItemConstructorOptions[] = [
    {
      label: "File",
      submenu: [
        {
          id: "projects",
          label: "Projects and Recents…",
          accelerator: "CmdOrCtrl+Shift+P",
          click: () => showHome(),
        },
        {
          id: "new-project",
          label: "New Project…",
          accelerator: "CmdOrCtrl+N",
          click: () => showHome("new"),
        },
        {
          label: "Open Folder…",
          accelerator: "CmdOrCtrl+Shift+O",
          click: () => void choose(true),
        },
        {
          label: "Open Model…",
          accelerator: "CmdOrCtrl+O",
          click: () => void choose(false),
        },
        { type: "separator" },
        {
          id: "folder-trust",
          label: "Review Folder Trust…",
          click: async (_item, focused) => {
            const project = Array.from(projects.values()).find((row) => row.window === focused);
            try {
              if (!project) throw new EngineError("E_FOLDER_REVIEW");
              await project.trust();
            } catch {
              const issue = diagnostic(new EngineError("E_FOLDER_REVIEW"));
              await dialog.showMessageBox({ type: "warning", message: issue.msg, detail: issue.fix });
            }
          },
        },
        {
          id: "setup",
          label: "Engine Setup and Recovery…",
          click: () => showHome("engine"),
        },
        {
          id: "choose-engine",
          label: "Choose Engine…",
          click: () => void chooseEngine(),
        },
        {
          id: "check-engine",
          label: "Check Engine",
          click: () => void check(true),
        },
        {
          id: "retry",
          label: "Retry",
          accelerator: "CmdOrCtrl+R",
          click: (_item, focused) => {
            // Some window managers transfer focus to the menu during activation.
            const target = focused ?? BrowserWindow.getFocusedWindow();
            const project = Array.from(projects.values()).find((row) => row.window === target);
            project?.retry();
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
const option = (flag: string) => {
  const index = process.argv.indexOf(flag);
  return index < 0 ? "" : process.argv[index + 1] || "";
};
if (process.argv.includes("--setup-from") || process.argv.includes("--rollback-engine")) {
  app.disableHardwareAcceleration();
  app.commandLine.appendSwitch("disable-gpu-shader-disk-cache");
  void app.whenReady().then(async () => {
    let response: object,
      status = 3;
    try {
      const rollback = process.argv.includes("--rollback-engine");
      if (rollback && process.argv.includes("--setup-from")) throw new EngineError("E_SETUP_MANIFEST");
      response = await manage(
        rollback
          ? null
          : {
              folder: option("--setup-from"),
              checksum: option("--sha256"),
              python: option("--python"),
              upgradeFrom: option("--upgrade-launcher-from"),
            },
      );
      status = 0;
    } catch (error) {
      response = { ok: false, error: diagnostic(error) };
    }
    try {
      writeSync(1, JSON.stringify(response) + "\n");
    } catch {
      /* no console */
    }
    app.exit(status);
  });
} else if (process.argv.includes("--check-engine")) {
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
    else showHome();
  });
  app.on("window-all-closed", () => app.quit());
  app.on("before-quit", (event) => {
    if (installing) {
      event.preventDefault();
      tell("progress", "Please wait for the engine check before quitting.");
    }
  });
  app.once("will-quit", (event) => {
    if (!pending.size) return;
    event.preventDefault();
    void Promise.allSettled(pending).then(() => app.quit());
  });
  void app.whenReady().then(async () => {
    registerHome(async (action, value) => {
      try {
        return await homeAction(action, value);
      } catch (error) {
        lastIssue = diagnostic(error).code;
        throw error;
      }
    });
    menu();
    const path = openFile ?? target;
    try {
      current();
    } catch (error) {
      lastIssue = diagnostic(error).code;
      afterSetup = path;
      showHome("engine");
      return;
    }
    if (path) open(path);
    else showHome();
  });
}

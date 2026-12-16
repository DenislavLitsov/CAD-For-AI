// CAD_For_AI viewer prototype: Home, the viewer and Connect your AI. Simulated engine and AI; real geometry.

import {
  $, $$, h, put, clear, icon, hydrateIcons, drawMark, n, unit, vec, ago, middleTruncate, copyText, installTooltips,
  toast, popover, closePopover, sheet, SUP2, SUP3, TIMES, ARROW, DOT, DEG, DIAM,
} from "./util.js";
import {
  faceLabel, edgeLabel, TYPE_WORD, TYPE_ICON, sizePhrase, promptChips, PROMPT_SUFFIX, diffModels, splitTop,
} from "./labels.js";
import { PROJECTS, APPS, CLIENT_LABEL, CLIENT_MONO, OP_WORDS, FINDING_DOCS, ENGINE } from "./data.js";
import { Viewport, Thumbs, loadModel, minFaceDistance } from "./viewport.js";
import { ViewCube } from "./viewcube.js";
import { Vector3 } from "three";

// --- state ------------------------------------------------------------------------------------------------------------
const S = {
  screen: null,
  back: "home",
  project: null,
  readOnlyFile: null,
  model: null,
  versions: {},
  shownV: 0,
  view: null,
  selection: [],
  hover: null,
  tab: "selection",
  settings: false,
  tool: null,
  filter: "all",
  section: null,
  compare: false,
  blink: false,
  overlay: "findings",
  xray: false, edges: true, grid: true,
  notes: [],
  nextNote: 2,
  selSavedAt: 0,
  readAt: null,
  receiptFor: null,
  ai: { working: false, label: null },
  activity: null,
  demoRunning: false,
  focusFinding: null,
  measurePts: [],
  apps: APPS.map((a) => ({ ...a })),
  leftOpen: true, rightOpen: true, focus: false,
  pointerDown: false,
  pendingSwap: null,
  loadToken: 0,
};
const T0 = Date.now();
const SCENE = new URLSearchParams(location.search).get("scene");
let engine = null;
let thumbs = null;
let cube = null;

const liveApps = () => S.apps.filter((a) => a.state === "connected");
const sampleProject = PROJECTS.find((p) => p.id === "sample");
const lastApp = () => liveApps()[0] || null;
const appLabel = () => (lastApp() ? lastApp().label : "your AI app");

// --- boot ---------------------------------------------------------------------------------------------------------------
function boot() {
  for (const svg of $$("svg[data-mark]")) drawMark(svg);
  drawDropArt($("svg[data-dz-art]"));
  hydrateIcons();
  installTooltips();
  document.addEventListener("click", onGlobalClick);
  document.addEventListener("keydown", onKey);
  document.addEventListener("keyup", (e) => { if (e.key === "Shift" && engine) engine.setShiftPan(false); });
  window.addEventListener("hashchange", route);
  matchMedia("(max-width: 1023px)").addEventListener("change", (e) => {
    S.compactInit = false;
    if (e.matches && S.screen === "viewer") renderViewer();
  });
  thumbs = new Thumbs();
  renderDock();
  route();
  window.__viewer = testApi();
  runScene();
}

function route() {
  const hash = (location.hash || "#home").slice(1);
  const [screen, arg] = hash.split("/");
  if (screen === "viewer") {
    const p = PROJECTS.find((x) => x.id === (arg || "sample")) || PROJECTS[0];
    if (!S.project || S.project.id !== p.id || S.readOnlyFile) openProject(p);
    show("viewer");
  } else if (screen === "file") {
    const p = PROJECTS.find((x) => x.id === arg && x.files.length) || sampleProject;
    if (!S.readOnlyFile || S.project !== p) openFile(p, p.files[0]);
    else show("viewer");
  } else if (screen === "connect") {
    show("connect");
  } else {
    show("home");
  }
}

function go(hash) {
  if (location.hash === "#" + hash) route();
  else location.hash = hash;
}

function show(screen) {
  if (S.screen && S.screen !== screen && screen === "connect") S.back = S.screen;
  S.screen = screen;
  for (const s of $$(".screen")) s.classList.toggle("active", s.id === `screen-${screen}`);
  closePopover();
  if (screen === "home") renderHome();
  if (screen === "connect") renderConnect();
  if (screen === "viewer") { ensureEngine(); renderViewer(); }
  renderDock();
}

function onGlobalClick(e) {
  const el = e.target.closest("[data-action]");
  if (!el) return;
  const a = el.dataset.action;
  const actions = {
    "goto-connect": () => go("connect"),
    back: () => go(S.back === "viewer" && S.project ? `viewer/${S.project.id}` : "home"),
    home: () => go("home"),
    theme: () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"),
    "new-project": newProject,
    "open-folder": () => folderBrowser("folder"),
    "open-file": () => folderBrowser("file"),
    "open-sample": () => go("viewer/sample"),
    "toggle-left": () => togglePanel("left"),
    "toggle-right": () => togglePanel("right"),
    settings: () => { S.settings = !S.settings; S.rightOpen = true; applyPanels(); renderInspector(); },
    "view-home": () => engine.view("iso"),
    "view-fit": () => fit(),
    projection: toggleProjection,
    "copy-generic": () => copySettingsGeneric(),
  };
  if (actions[a]) { e.preventDefault(); actions[a](); }
}

function setTheme(t) {
  document.documentElement.dataset.theme = t;
  try { sessionStorage.setItem("cfa-theme", t); } catch { /* private mode */ }
  if (engine) engine.setTheme();
  if (S.screen === "home") renderHome();
  if (S.screen === "viewer") { renderProjectPanel(); renderInspector(); }
  renderDock();
}

// --- Home ---------------------------------------------------------------------------------------------------------------
function drawDropArt(svg) {
  if (!svg) return;
  const NS = "http://www.w3.org/2000/svg";
  const p = (d, cls, extra = {}) => {
    const e = document.createElementNS(NS, "path");
    e.setAttribute("d", d);
    e.setAttribute("style", cls);
    for (const [k, v] of Object.entries(extra)) e.setAttribute(k, v);
    svg.appendChild(e);
  };
  p("M60 14 100 37 100 83 60 106 20 83 20 37Z", "fill: color-mix(in srgb, var(--accent) 6%, transparent); stroke: var(--border-strong); stroke-width: 1.2; stroke-dasharray: 3 3");
  p("M60 30 86 45 86 75 60 90 34 75 34 45Z", "fill: var(--surface-2); stroke: var(--text-2); stroke-width: 1.4; stroke-linejoin: round");
  p("M60 30 86 45 60 60 34 45Z", "fill: var(--accent); opacity: 0.9");
  p("M34 45 60 60 86 45 M60 60V90", "fill: none; stroke: var(--text-2); stroke-width: 1.4; stroke-linejoin: round");
  p("M60 6V20 M54 14 60 20 66 14", "fill: none; stroke: var(--accent); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round");
  const c = document.createElementNS(NS, "circle");
  c.setAttribute("cx", "92"); c.setAttribute("cy", "88"); c.setAttribute("r", "9");
  c.setAttribute("style", "fill: var(--ai)");
  svg.appendChild(c);
  p("M88.5 88h7 M92 84.5v7", "fill: none; stroke: var(--on-ai); stroke-width: 1.8; stroke-linecap: round");
}

const pinned = new Set();
const hiddenRecent = new Set();

function renderHome() {
  const grid = $("#recent-grid");
  clear(grid);
  const recent = PROJECTS.filter(p => !hiddenRecent.has(p.id))
    .sort((a, b) => Number(pinned.has(b.id)) - Number(pinned.has(a.id)));
  $("#recent-count").textContent = `${recent.length} project${recent.length === 1 ? "" : "s"}`;
  for (const p of recent) {
    const thumb = h("div.thumb", p.thumb ? h("div.empty", h("span.spin")) : h("div.empty", icon("folder-open"), "Empty project"));
    const open = h("button.proj-open", { onclick: () => go(`viewer/${p.id}`), "aria-label": `Open ${p.name}` },
      thumb,
      h("div.meta",
        h("div.name", p.name, p.id === "sample" ? h("span.pill.soft-ai", { "data-tip": "Your AI works in this folder" }, icon("sparkles"), "AI folder") : null),
        h("div.path", { title: p.path }, middleTruncate(p.path, 38)),
        h("div.when", icon("clock"), ago(p.ago_s), p.by ? [` ${DOT} `, CLIENT_LABEL[p.by]] : [` ${DOT} `, "no AI changes yet"])));
    const isPinned = pinned.has(p.id);
    const card = h("div.proj", open,
      h("div.hover-actions",
        h("button.btn.icon.dense", {
          "data-tip": isPinned ? "Unpin" : "Pin to the top",
          "aria-label": `${isPinned ? "Unpin" : "Pin"} ${p.name}`, "aria-pressed": String(isPinned), id: `pin-${p.id}`,
          onclick: () => {
            if (isPinned) pinned.delete(p.id); else pinned.add(p.id);
            renderHome();
            document.getElementById(`pin-${p.id}`).focus();
          },
        }, icon(isPinned ? "pin-off" : "pin")),
        h("button.btn.icon.dense", {
          "data-tip": "Remove from recent", "aria-label": `Remove ${p.name} from recent`,
          onclick: () => {
            hiddenRecent.add(p.id);
            renderHome();
            toast({ ico: "info", title: `${p.name} removed from recent projects`,
              actions: [{ label: "Undo", run: () => { hiddenRecent.delete(p.id); renderHome(); } }] });
          },
        }, icon("x"))));
    grid.appendChild(card);
    if (p.thumb) {
      loadModel(p.thumb.model, p.thumb.v)
        .then((view) => thumbs.render(view, { w: 640, h: 400 }))
        .then((url) => clear(thumb, h("img", { src: url, alt: `${p.name} preview` })))
        .catch((err) => { console.warn(err); clear(thumb, h("div.empty", icon("image"), "No preview")); });
    }
  }
  renderYourAI();
  const dz = $("#dropzone");
  if (!dz.dataset.bound) {
    dz.dataset.bound = "1";
    dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("over"); });
    dz.addEventListener("dragleave", () => dz.classList.remove("over"));
    dz.addEventListener("drop", (e) => {
      e.preventDefault();
      dz.classList.remove("over");
      const f = e.dataTransfer.files && e.dataTransfer.files[0];
      toast({ ico: "file-up", title: f ? `Would open ${f.name}` : "Dropped", text: "The product hands dropped files to the local CAD engine, which opens them read-only. The prototype only shows the sample files." });
    });
  }
}

function renderYourAI() {
  const card = $("#yourai-card");
  const live = liveApps();
  clear(card);
  if (!live.length) {
    put(card,
      h("div.row", h("span.sel-ico", icon("plug")), h("h3", "Connect your AI app")),
      h("p", "Claude Desktop, Claude Code, Grok Build, VS Code or Codex: one click adds the CAD tools. Your AI then works in the folder you open here."),
      h("div.tiles", S.apps.map((a) => h("span.mono-tile", { "data-tip": a.label }, a.mono))),
      h("button.btn.primary", { onclick: () => go("connect") }, icon("plug"), "Connect your AI"));
  } else {
    put(card,
      h("div.row", h("span.sel-ico", { style: { background: "var(--ai-soft)", color: "var(--ai-text)" } }, icon("bot")), h("h3", "Your AI")),
      h("div", { style: { display: "flex", flexDirection: "column", gap: "8px" } },
        live.map((a) => h("div.row", h("span.mono-tile", a.mono, h("span.state.on")), h("div", h("b", a.label), h("div.t3.small", `Connected ${DOT} works in the folder you open`)))),
        S.apps.filter((a) => a.state === "waiting").map((a) => h("div.row", h("span.mono-tile", a.mono, h("span.state.wait")), h("div", h("b", a.label), h("div.t3.small", "Waiting for a restart"))))),
      h("p.small", "These connections are simulated. Try the connection steps without changing your apps."),
      h("button.btn", { onclick: () => go("connect") }, icon("plug"), "Connect another app"));
  }
}

function newProject() {
  sheet((box, close) => {
    const name = h("input.input", { value: "Desk hook 2", "aria-label": "Project name" });
    const create = () => {
      const n = name.value.trim() || "Untitled";
      const id = `new-${PROJECTS.length}`;
      PROJECTS.unshift({ id, name: n, path: `~/CAD_For_AI/${n}`, ago_s: 0, by: null, models: [], files: [], thumb: null });
      close();
      go(`viewer/${id}`);
    };
    name.addEventListener("keydown", (e) => { if (e.key === "Enter") create(); });
    put(box,
      h("div.sheet-head", h("h2", "New project"), h("div.t3.small", { style: { marginTop: "4px" } }, "An empty folder your AI can work in. Your AI app gets nothing until you ask it for a part.")),
      h("div.sheet-body", { style: { padding: "14px 18px", display: "flex", flexDirection: "column", gap: "12px" } },
        h("label", { style: { display: "flex", flexDirection: "column", gap: "6px" } }, h("span.label.t2", "Name"), name),
        h("div", { style: { display: "flex", flexDirection: "column", gap: "6px" } }, h("span.label.t2", "Location"),
          h("div.row", h("span.mono", { style: { flex: "1", padding: "7px 10px", borderRadius: "6px", background: "var(--surface)", border: "1px solid var(--border)" } }, "~/CAD_For_AI/"),
            h("button.btn", { onclick: () => toast({ ico: "folder-open", title: "Change location", text: "The desktop app opens your system's folder dialog; browser mode shows the folder browser. (Prototype.)" }) }, "Change")))),
      h("div.sheet-foot", h("span.t3.small", "Adds cadforai.json; nothing else."), h("span.spacer"), h("button.btn", { onclick: close }, "Cancel"), h("button.btn.primary", { onclick: create }, icon("folder-plus"), "Create")));
    setTimeout(() => { name.focus(); name.select(); }, 30);
  });
}

function folderBrowser(kind) {
  const entries = [
    ...PROJECTS.map((p) => ({ name: p.path.split("/").pop(), id: p.id, kind: "folder", note: p.id === "sample" ? "AI folder" : null, sub: `${p.models.length} model${p.models.length === 1 ? "" : "s"}` })),
    { name: "plate.stl", kind: "file", id: "plate-file", sub: "29.4 KB", note: "opens read-only" },
  ].filter((e) => kind === "folder" ? e.kind === "folder" : true);
  let chosen = kind === "folder" ? entries[0] : entries.find((e) => e.kind === "file");
  sheet((box, close) => {
    const list = h("div", { role: "listbox" });
    const hint = h("span.t3.small");
    const paint = () => {
      hint.textContent = chosen.kind === "file"
        ? "Opens read-only. Nothing is written beside the file."
        : "Adds cadforai.json and a hidden .cadforai folder to the project.";
      clear(list, entries.map((e) => h("button.fs-row", {
        role: "option", "aria-selected": String(e === chosen),
        onclick: () => { chosen = e; paint(); }, ondblclick: () => { chosen = e; openChosen(); },
      }, h("span.fs-ico", icon(e.kind === "folder" ? "folder" : "file-box")), h("div", h("div.fs-name", e.name), h("div.t3.small", e.sub)), e.note ? h("span.pill.soft-ai", { style: { marginLeft: "auto" } }, e.note) : null)));
    };
    const openChosen = () => {
      close();
      if (chosen.kind === "file") openFile(sampleProject, sampleProject.files[0]);
      else go(`viewer/${chosen.id}`);
    };
    paint();
    put(box,
      h("div.sheet-head", h("h2", kind === "folder" ? "Open a folder as a project" : "Open a file"),
        h("div.crumbs", icon("house"), "~", icon("chevron-right"), h("b", "CAD_For_AI")),
        h("div.t3.small", { style: { marginTop: "6px" } }, "Browser mode: the local CAD engine lists your folders (names only, never file contents). The desktop app uses your system's Open dialog.")),
      h("div.sheet-body", list),
      h("div.sheet-foot", hint, h("span.spacer"),
        h("button.btn", { onclick: close }, "Cancel"), h("button.btn.primary", { onclick: openChosen }, "Open")));
  });
}

// --- Connect your AI --------------------------------------------------------------------------------------------------
function entryJson(app, scriptsOff = true) {
  const e = JSON.parse(JSON.stringify(app.entry || {}));
  if (!scriptsOff && e.env) delete e.env.CADFORAI_ALLOW_SCRIPTS;
  return e;
}

// Claude Desktop: the settings-file route
const CD_FILE_ENTRY = { command: "<launcher>", args: ["serve", "mcp"], env: { CADFORAI_CLIENT: "claude-desktop", CADFORAI_START_DIR: "-", CADFORAI_ALLOW_SCRIPTS: "0" } };

function diffFor(app) {
  const scriptsOff = !app.allowScripts;
  const pre = h("pre.diff");
  if (app.format === "mcpb" && !app.fileRoute) {
    put(pre, h("span.ctx", "// manifest.json of cad-for-ai.mcpb (built for this computer)"), h("span.ctx", '"server": { "type": "node", "mcp_config":'));
    const cfg = { command: "node", args: ["${__dirname}/server/index.js"], env: { CADFORAI_COMMAND: "<launcher>", CADFORAI_CLIENT: "claude-desktop", CADFORAI_START_DIR: "-", CADFORAI_ALLOW_SCRIPTS: "${user_config.allow_scripts}" } };
    for (const l of JSON.stringify(cfg, null, 2).split("\n")) put(pre, h("span.add", "  " + l));
    put(pre, h("span.ctx", "}"), h("span.ctx", "// Claude Desktop's settings file is not touched"));
  } else if (app.format === "json" || app.format === "mcpb") {
    const e = app.format === "mcpb" ? JSON.parse(JSON.stringify(CD_FILE_ENTRY)) : entryJson(app, scriptsOff);
    if (!scriptsOff) delete e.env.CADFORAI_ALLOW_SCRIPTS;
    const body = JSON.stringify({ "cad-for-ai": e }, null, 2).split("\n").slice(1, -1);
    put(pre, h("span.ctx", "{"), h("span.ctx", '  "mcpServers": {'), h("span.ctx", '    "filesystem": { ... },'));
    for (const l of body) put(pre, h("span.add", "+  " + l));
    put(pre, h("span.ctx", "  }"), h("span.ctx", "}"));
  } else if (app.format === "toml") {
    const lines = ["[mcp_servers.cad-for-ai]", "command = '<launcher>'", 'args = ["serve", "mcp"]', "startup_timeout_sec = 60", "", "[mcp_servers.cad-for-ai.env]", 'CADFORAI_CLIENT = "codex"'];
    if (scriptsOff) lines.push('CADFORAI_ALLOW_SCRIPTS = "0"');
    put(pre, h("span.ctx", "# ~/.codex/config.toml (other tables unchanged)"));
    for (const l of lines) put(pre, h("span.add", "+ " + l));
  } else {
    put(pre, h("span.ctx", "# runs once, no shell; check with: claude mcp get cad-for-ai"));
    put(pre, h("span.add", "$ " + (scriptsOff ? app.command : app.command.replace(" --env CADFORAI_ALLOW_SCRIPTS=0", ""))));
  }
  return pre;
}

function renderConnect() {
  const grid = $("#app-grid");
  clear(grid);
  const order = [...S.apps].sort((a, b) => (b.installed - a.installed));
  for (const app of order) grid.appendChild(appCard(app));
  const gen = $("#generic-settings");
  clear(gen, JSON.stringify({ mcpServers: { "cad-for-ai": { command: "<launcher>", args: ["serve", "mcp"], env: { CADFORAI_CLIENT: "other", CADFORAI_ALLOW_SCRIPTS: "0" } } } }, null, 2));
}

function appCard(app) {
  const st = app.state;
  const ext = app.format === "mcpb" && !app.fileRoute;
  const pill = {
    connected: h("span.pill.pass", icon("check"), "Connected"),
    waiting: h("span.pill.warn", icon("refresh-cw"), ext ? "Waiting for Install" : "Restart needed"),
    apply: h("span.pill.warn", icon("refresh-cw"), "Restart to apply"),
    none: h("span.pill.outline", "Not connected"),
  }[st];
  const restartRule = app.fileRoute ? app.fileRestart : app.restart;
  let stateText;
  if (st === "connected") {
    stateText = h("div.ac-state", h("b", app.since || "Started the CAD engine just now"), ". ", app.id === "claude-desktop" ? ["Works in ", h("b", S.project ? S.project.name : "Sample"), " (follows this window)."] : "Works in the folder this window shows.");
  } else if (st === "waiting") {
    stateText = h("div.ac-state", h("b", "Waiting: "), restartRule, " Connected shows as soon as it starts the CAD engine.");
  } else if (st === "apply") {
    stateText = h("div.ac-state", h("b", `Restart ${app.label} to apply: `), `Python scripts are now ${app.allowScripts ? "on" : "off"}. ${app.fileRestart || app.restart}`);
  } else if (ext) {
    stateText = h("div.ac-state", "Opens the CAD_For_AI extension in Claude Desktop's own installer. You check it and click Install; its settings file stays as it is.");
  } else {
    stateText = h("div.ac-state", app.format === "cli" ? "Runs the claude CLI once to add the server at user scope." : ["Adds the entry ", h("span.mono", "cad-for-ai"), " to ", h("span.mono", app.format === "mcpb" ? app.settingsFile : app.file), "."]);
  }
  const kv = ext
    ? [h("dt", "Method"), h("dd", "Extension: builds <state dir>\\connect\\cad-for-ai.mcpb and opens it"),
      h("dt", "Settings file"), h("dd", "unchanged"),
      h("dt", "Remove"), h("dd", "Claude Desktop: Settings > Extensions")]
    : [h("dt", "Method"), h("dd", app.format === "mcpb" ? "Settings file (fallback)" : app.method),
      h("dt", "File"), h("dd", app.format === "mcpb" ? app.settingsFile : app.file),
      h("dt", "Backup"), h("dd", app.format === "cli" ? "not needed: the claude CLI owns its settings file" : `<state dir>\\connect\\backups\\${app.id}-20261211T101500.${app.format === "toml" ? "toml" : "json"}`)];
  const details = h("div.hidden", { style: { display: "flex", flexDirection: "column", gap: "8px" } },
    h("dl.kv", kv, h("dt", "<launcher>"), h("dd", "%LOCALAPPDATA%\\cadforai\\desktop\\launcher\\venv\\Scripts\\cadforai.exe (written out in full)")),
    diffFor(app));
  let primary;
  if (st === "connected" || st === "apply") {
    primary = h("button.btn", { onclick: () => disconnectApp(app) }, icon("unplug"), "Disconnect");
  } else if (st === "waiting") {
    primary = h("button.btn", { disabled: true }, h("span.spin"), ext ? "Waiting for Claude Desktop" : `Waiting for ${app.label}`);
  } else if (ext) {
    primary = h("button.btn.primary", { onclick: () => connectApp(app) }, icon("package-open"), "Install the extension");
  } else {
    primary = h("button.btn.primary", { onclick: () => connectApp(app) }, icon("plug"), "Connect");
  }
  const sw = h("button.switch", { role: "switch", "aria-checked": String(!!app.allowScripts), "aria-label": "Allow Python scripts", onclick: () => {
    app.allowScripts = !app.allowScripts;
    if (app.allowScripts) toast({ kind: "fail", ico: "triangle-alert", title: `Python scripts allowed for ${app.label}`, text: "Scripts run with your permissions and can read or change any file you can." });
    if (app.state === "connected") app.state = "apply";
    renderConnect();
  } });
  return h(`div.card.app-card.${st === "connected" ? "connected" : st === "waiting" || st === "apply" ? "waiting" : "none"}`,
    h("div.ac-head", h("span.mono-tile.lg", app.mono), h("div.ac-title", h("b", app.label), h("span.sub", app.formerly || (app.fileRoute ? "Settings file" : app.method))), h("span.spacer"),
      app.installed ? h("span.pill.soft-pass", { style: { marginRight: "4px" } }, "Installed") : null, pill),
    stateText,
    h("div.ac-actions", primary,
      st === "none" && app.format === "mcpb" ? h("button.btn.ghost.dense", { onclick: () => { app.fileRoute = !app.fileRoute; renderConnect(); } }, app.fileRoute ? "Use the extension instead" : "Edit the settings file instead") : null,
      st === "waiting" || st === "apply" ? h("button.sim-link", { onclick: () => setApp(app, "connected", `${app.label} started the CAD engine. Connected.`), "data-tip": "Prototype only: pretend the app restarted or installed" }, ext && st === "waiting" ? "simulate Install" : "simulate restart") : null,
      h("label.ac-switch", "Allow Python scripts", sw)),
    h("div.ac-more",
      h("button.btn.ghost.dense", { onclick: (e) => { details.classList.toggle("hidden"); e.currentTarget.setAttribute("aria-expanded", String(!details.classList.contains("hidden"))); }, "aria-expanded": "false" }, icon("file-pen-line"), "What changes"),
      h("button.btn.ghost.dense", { onclick: () => copySettings(app) }, icon("copy"), "Copy settings"),
      app.link ? h("button.btn.ghost.dense", { "data-tip": app.link.scheme, onclick: () => toast({ ico: "external-link", title: app.link.label, text: `Opens ${app.link.scheme.split("?")[0]} so ${app.label} shows its own install page. (Prototype: not opened.)` }) }, icon("external-link"), app.link.label) : null,
      ext ? null : h("button.btn.ghost.dense", { onclick: () => toast({ ico: "history", title: "Restore previous entry", text: `Lists the backups of ${app.format === "mcpb" ? app.settingsFile : app.file} (newest 10). (Prototype: none restored.)` }) }, icon("history"), "Restore previous entry")),
    details);
}

function connectApp(app) {
  const ext = app.format === "mcpb" && !app.fileRoute;
  setApp(app, "waiting", ext ? "Opened cad-for-ai.mcpb. Claude Desktop shows its install dialog: check it and click Install." : `Added cad-for-ai to ${app.label} after a backup. ${app.fileRoute ? app.fileRestart : app.restart}`);
  setTimeout(() => { if (app.state === "waiting") setApp(app, "connected", `${app.label} started the CAD engine. Connected.`); }, 6000);
}

function disconnectApp(app) {
  if (app.format === "mcpb" && !app.fileRoute) {
    toast({ ico: "unplug", title: "Remove it in Claude Desktop", text: "Settings > Extensions. This card turns to Not connected when the extension is gone." });
    setTimeout(() => setApp(app, "none", "Removed by Claude Desktop."), 3000);
    return;
  }
  setApp(app, "none", `Removed cad-for-ai from ${app.label} after a new backup. Nothing else changed.`);
}

function setApp(app, state, msg) {
  app.state = state;
  if (state === "connected") app.since = "Started the CAD engine just now";
  if (msg) toast({ kind: state === "connected" ? "ai" : "accent", ico: state === "connected" ? "check" : state === "waiting" ? "refresh-cw" : "unplug", title: app.label, text: msg });
  if (S.screen === "connect") renderConnect();
  if (S.screen === "viewer") renderAIChip();
  if (S.screen === "home") renderYourAI();
}

async function copySettings(app) {
  let text;
  if (app.format === "mcpb") text = JSON.stringify({ mcpServers: { "cad-for-ai": CD_FILE_ENTRY } }, null, 2);
  else if (app.format === "json") text = JSON.stringify({ mcpServers: { "cad-for-ai": entryJson(app, !app.allowScripts) } }, null, 2);
  else if (app.format === "cli") text = app.command;
  else text = "[mcp_servers.cad-for-ai]\ncommand = '<launcher>'\nargs = [\"serve\", \"mcp\"]\nstartup_timeout_sec = 60\n\n[mcp_servers.cad-for-ai.env]\nCADFORAI_CLIENT = \"codex\"\nCADFORAI_ALLOW_SCRIPTS = \"0\"\n";
  await copySettingsExample(text);
}

async function copySettingsGeneric() {
  await copySettingsExample($("#generic-settings").textContent);
}

async function copySettingsExample(text) {
  const copied = await copyText(text);
  toast(copied
    ? { ico: "copy", title: "Example copied", text: "This demo uses a placeholder launcher path." }
    : { ico: "info", title: "Clipboard unavailable", text: "Select and copy the example manually." });
}

// --- viewer: opening ---------------------------------------------------------------------------------------------------
function cubeFrame() {
  const stage = $("#canvas-wrap").getBoundingClientRect();
  const cube = $(".vc-wrap").getBoundingClientRect();
  const bar = ($("#selbar").offsetHeight ? $("#selbar") : $("#toolbar")).getBoundingClientRect();
  // On narrow screens the project and details panels overlap the canvas.
  const left = compact() && S.leftOpen && !S.focus ? $(".panel.left").offsetWidth : 0;
  const bottom = compact() && S.rightOpen && !S.focus ? Math.max(0, stage.bottom - $("#inspector").getBoundingClientRect().top) : 0;
  const sidePad = stage.right - cube.left + 10;
  const bottomPad = Math.max(10, stage.bottom - bar.top - bottom + 10);
  // Keep the part centered in the uncovered canvas with room for the floating tools.
  return {
    x: left / stage.width, y: bottom / stage.height,
    width: Math.max(0.1, Math.min(0.8, (stage.width - left - 2 * sidePad) / stage.width)),
    height: Math.max(0.1, Math.min(0.8, (stage.height - bottom - 2 * bottomPad) / stage.height)),
  };
}

function ensureEngine() {
  if (engine) return;
  engine = new Viewport($("#gl"), $("#canvas-wrap"));
  engine.instant = !!SCENE || matchMedia("(prefers-reduced-motion: reduce)").matches;
  cube = new ViewCube($("#viewcube-host"), engine, (dir, pointer) => {
    if (pointer) $("#canvas-wrap").focus({ preventScroll: true });
    S.fitToggle = false;
    S.lastKeyView = null;
    engine.view(dir, { frame: cubeFrame() });
  });
  engine.on("move", onMove);
  engine.on("leave", () => setHover(null));
  engine.on("click", onClick);
  engine.on("dblclick", onDblClick);
  engine.on("render", updateOverlays);
  engine.on("grid", (major) => { $("#sb-grid").lastChild.textContent = `Grid ${major >= 1 ? major : major.toFixed(1)} mm`; });
  engine.on("pointerdown", () => { S.pointerDown = true; $("#canvas-wrap").focus({ preventScroll: true }); });
  engine.on("pointerup", () => { S.pointerDown = false; S.lastInput = Date.now(); });
  engine.on("controlend", () => { S.lastInput = Date.now(); });
  renderToolbar();
}

function openProject(p) {
  hiddenRecent.delete(p.id);
  S.project = p;
  S.readOnlyFile = null;
  S.selection = [];
  S.section = null;
  S.compare = false;
  S.blink = false;
  S.tool = null;
  S.measurePts = [];
  S.focusFinding = null;
  S.versions = Object.fromEntries(p.models.map((m) => [m.name, [...m.versions]]));
  if (p.id === "sample" && S.demoDone) S.versions.bracket = [1, 2, 3];
  S.notes = p.id === "sample" ? initialNotes() : [];
  S.model = p.models.length ? p.models[0].name : null;
  S.shownV = S.model ? latest() : 0;
  S.view = null;
  S.leftOpen = p.models.length >= 2 || p.files.length > 0;
  ensureEngine();
  if (engine.section) engine.setSection(null);
  engine.setCompare(null);
  if (S.model) loadShown("first");
  else {
    S.loadToken++;
    S.view = null;
    if (engine.current) { engine.root.remove(engine.current.group); engine.current = null; engine.grid.visible = false; engine.shadow.visible = false; engine.invalidate(); }
  }
}

function openFile(project, file) {
  S.project = project;
  S.readOnlyFile = file;
  S.selection = [];
  S.versions = { [file.model]: [1] };
  S.model = file.model;
  S.shownV = 1;
  S.notes = [];
  S.compare = false;
  S.section = null;
  if (location.hash !== `#file/${project.id}`) history.pushState(null, "", `#file/${project.id}`);
  ensureEngine();
  if (engine.section) engine.setSection(null);
  engine.setCompare(null);
  loadShown("first");
  show("viewer");
}

function initialNotes() {
  return [{
    id: "n1", n: 1, text: "Round the top edge of this hole, 2 mm", ref: "hole.wall[0]", at_mm: [9.2, -1.6, 7.6], normal: [0.96, 0.26, 0],
    v: 2, camera: null, status: "open", by: "you", t: T0 - 95000, seen: false, reply: null,
  }];
}

const latest = () => Math.max(...(S.versions[S.model] || [1]));

async function loadShown(mode = "swap", glow = []) {
  const token = ++S.loadToken;
  const view = await loadModel(S.model, S.shownV);
  if (token !== S.loadToken) return; // a newer project, model or version was asked for meanwhile
  S.view = view;
  engine.show(view, { mode, glow });
  if (S.compare) await applyCompare();
  engine.setSelection(S.selection);
  applyOverlay();
  if (S.section) applySection();
  renderViewer();
  announce(`${S.model} version ${S.shownV} shown`);
}

// --- viewer: rendering --------------------------------------------------------------------------------------------------
function renderViewer() {
  if (S.screen !== "viewer") return;
  if (compact() && !S.compactInit) { S.compactInit = true; S.rightOpen = false; S.leftOpen = false; }
  applyPanels();
  renderSelBar();
  renderTopbar();
  renderBanners();
  renderProjectPanel();
  renderInspector();
  renderAsk();
  renderTimeline();
  renderLegend();
  renderChips();
  renderEmpty();
  renderActivity();
  renderToolbar();
  $("#canvas-wrap").setAttribute("aria-label", S.model ? `3D view of ${S.model} v${S.shownV}` : "3D view, empty");
  $("#canvas-wrap").classList.toggle("no-model", !S.model);
  if (engine) engine.invalidate();
}

const compact = () => matchMedia("(max-width: 1023px)").matches;

function renderSelBar() {
  const bar = $("#selbar");
  if (!bar) return;
  clear(bar);
  if (!S.view) return;
  const s = S.selection[0];
  const label = !s ? "Ask your AI" : s.kind === "edge" ? edgeLabel(s.ref) : faceLabel(s.ref, selFace(s));
  let chips = promptChips(S.selection.map((x) => x.finding ? { kind: "finding", letter: x.finding } : x), S.view);
  if (S.model && S.shownV < latest()) chips = [`Continue from ${S.model} v${S.shownV}`, ...chips.slice(0, 2)];
  put(bar, h("span.sb-label", label), h("div.sb-chips", chips.map((c) => h("button.pchip", { onclick: () => askCopy(c), "data-tip": "Copy this prompt" }, c))),
    h("button.btn.ghost.dense", { onclick: () => togglePanel("right"), "data-tip": "Details" }, icon("chevron-up"), "Details"));
}

function applyPanels() {
  const g = $("#viewer-grid");
  g.classList.toggle("left-closed", !S.leftOpen);
  g.classList.toggle("left-open", S.leftOpen);
  g.classList.toggle("right-closed", !S.rightOpen);
  g.classList.toggle("focus", S.focus);
  requestAnimationFrame(() => engine && engine.resize());
}

function togglePanel(side) {
  if (side === "left") S.leftOpen = !S.leftOpen; else S.rightOpen = !S.rightOpen;
  S.focus = false;
  applyPanels();
}

function verdictOf(view) { return view && view.overlay ? view.overlay.verdict : null; }

function renderTopbar() {
  const p = S.project;
  $("#folder-name").textContent = p ? p.name : "";
  const holds = true;
  const here = $("#ai-here");
  here.classList.toggle("amber", !holds);
  clear(here, h(`span.dot.${holds ? "pass" : "amber"}`), holds ? "AI works here" : "AI works in Sample");
  const chip = $("#folder-chip");
  chip.onclick = () => folderPopover(chip);
  const crumb = $("#crumb");
  clear(crumb);
  if (S.model) {
    const v = S.view;
    const verdict = verdictOf(v);
    put(crumb, icon("chevron-right"), h("span.model", S.readOnlyFile ? S.readOnlyFile.path.split("/").pop() : S.model),
      h("span.ver.hide-sm", `v${S.shownV}`, h("span.t3", ` of ${latest()}`)),
      verdict ? h(`span.pill.${verdict}`, { "data-tip": `${v.overlay.op.split("@")[0]}: ${v.overlay.summary}` }, verdict.toUpperCase()) : null,
      S.readOnlyFile ? h("span.pill.outline", icon("lock"), "Read-only") : null);
  }
  renderAIChip();
}

function renderAIChip() {
  const chip = $("#ai-chip");
  if (!chip) return;
  const live = liveApps();
  clear(chip);
  chip.classList.toggle("working", S.ai.working);
  if (!live.length) {
    put(chip, h("span.mono-tile", icon("plug")), h("span.ai-text", h("b", "No AI connected"), h("span", "Connect")));
    chip.onclick = () => go("connect");
    return;
  }
  const a = live[0];
  const holds = true;
  put(chip,
    h("span.mono-tile", h("span.aura"), a.mono, h(`span.state.${holds ? "on" : "wait"}`)),
    live.length > 1 ? h("span.mono-tile", { style: { marginLeft: "-10px" } }, live[1].mono, h("span.state.on")) : null,
    h("span.ai-text", h("b", live.length > 1 ? `${a.label} +${live.length - 1}` : a.label),
      S.ai.working ? h("span.ai", S.ai.label || "working") : h("span", holds ? `works in ${S.project ? S.project.name : "this folder"}` : "works in Sample")));
  chip.setAttribute("data-tip", holds ? `${a.label} works in ${S.project ? S.project.name : ""} (follows this window)` : `${a.label} works in Sample`);
  chip.onclick = () => aiPopover(chip);
}

function folderPopover(anchor) {
  const p = S.project;
  const holds = true;
  popover(anchor, (el) => {
    put(el,
      h("div.pop-row.ok", icon(holds ? "circle-check" : "triangle-alert"), h("div", holds ? h("b", "Your AI's CAD tools work in this folder") : h("b", "Your AI works in Sample"),
        h("div.t2.small", holds ? "They can only create and change files inside it. Open another folder to move them." : "This window does not hold the AI folder."),
        holds ? null : h("button.btn.dense", { style: { marginTop: "6px" }, onclick: () => toast({ ico: "check", title: "The AI now works here", kind: "ai", text: "Claude Desktop follows this window. (Prototype.)" }) }, "Let the AI work here"))),
      liveApps().map((a) => h("div.pop-row", icon("shield-check"), h("div", h("b", `${a.label}: Python scripts ${a.allowScripts ? "on" : "off (safe)"}`), h("div.t2.small", "Change it in ", h("a", { href: "#connect" }, "Connect your AI"), ".")))),
      h("div.pop-row", icon("info"), h("div.t2.small", "Your AI app may also have its own tools (files, shell) that this does not limit.")),
      h("div.pop-path", h("span.mono", { style: { flex: "1", overflowWrap: "anywhere" } }, p.path), h("button.btn.ghost.icon.dense", { "aria-label": "Copy path", "data-tip": "Copy path", onclick: async () => { await copyText(p.path); toast({ ico: "copy", title: "Path copied" }); } }, icon("copy"))));
  }, { width: 340 });
}

function aiPopover(anchor) {
  popover(anchor, (el) => {
    for (const a of liveApps()) {
      put(el, h("div.pop-row.ai", h("span.mono-tile", a.mono, h("span.state.on")), h("div",
        h("b", a.label),
        h("div.t2.small", "Works in ", h("b", S.project ? S.project.name : "Sample"), " (follows this window)"),
        h("div.t3.small", `Python scripts ${a.allowScripts ? "on" : "off"} ${DOT} engine ${ENGINE} ${DOT} last call ${S.activity ? ago((Date.now() - S.activity.t) / 1000) : "3 min ago"}`))));
    }
    put(el, h("div.divider"), h("button.menu-item", { onclick: () => { closePopover(); go("connect"); } }, icon("plug"), "Connect your AI"));
  }, { align: "end", width: 320 });
}

function renderBanners() {
  const host = $("#banners");
  clear(host);
  if (S.readOnlyFile) {
    put(host, h("div.banner", icon("lock"), h("span", h("b", `Opened ${S.readOnlyFile.path.split("/").pop()} read-only.`), " Nothing is written beside the file. Pins need a project folder."), h("span.spacer"),
      h("button.btn.dense", { onclick: () => go(`viewer/${S.project.id}`) }, "Open its folder as a project")));
  }
}

function renderProjectPanel() {
  const list = $("#project-list");
  clear(list);
  const p = S.project;
  if (!p) return;
  if (p.models.length) {
    put(list, h("div.group-head", icon("boxes"), "Models", h("span.count", String(S.readOnlyFile ? 1 : p.models.length))));
    const models = S.readOnlyFile ? [{ name: S.readOnlyFile.model, kind: "mesh" }] : p.models;
    for (const m of models) {
      const vs = S.versions[m.name] || [1];
      const thumb = h("span.mthumb");
      const lv = Math.max(...vs);
      const row = h("button.model-row", { "aria-current": String(m.name === S.model), onclick: () => switchModel(m.name) },
        thumb,
        h("span.mtext", h("b", S.readOnlyFile ? S.readOnlyFile.path.split("/").pop() : m.name), h("span", `${vs.length} version${vs.length === 1 ? "" : "s"} ${DOT} ${m.kind === "brep" ? "B-rep" : "mesh"}`)),
        m.name === "bracket" ? h(`span.dot.${S.demoDone ? "fail" : "warn"}`, { "data-tip": S.demoDone ? "Latest check: fail" : "Latest check: warn" }) : null,
        h("span.eye", { role: "button", "aria-label": "Hide or show", "data-tip": "Hide or show (H)" }, icon("eye")));
      put(list, row);
      loadModel(m.name, lv).then((view) => thumbs.render(view, { w: 96, h: 96 })).then((url) => clear(thumb, h("img", { src: url, alt: "" }))).catch(() => {});
    }
  }
  if (p.files.length && !S.readOnlyFile) {
    put(list, h("div.group-head", icon("files"), "Files", h("span.count", String(p.files.length))));
    for (const f of p.files) {
      put(list, h("button.file-row", { onclick: () => openFile(p, f), "data-tip": "Opens read-only" }, icon("file-box"), h("span", f.path), h("span.fsize", `${(f.bytes / 1024).toFixed(1)} KB`)));
    }
  }
  const foot = $("#project-foot");
  clear(foot,
    h("div.row", icon("folder"), h("span.mono", { style: { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" } }, middleTruncate(p.path, 30))),
    h("div.row", icon("shield-check"), "Python scripts off (safe mode)"));
}

function switchModel(name) {
  if (name === S.model) return;
  S.model = name;
  S.shownV = latest();
  S.selection = [];
  S.compare = false;
  engine.setCompare(null);
  loadShown("first");
}

// --- toolbar, legend, chips ---------------------------------------------------------------------------------------------
function renderToolbar() {
  const tb = $("#toolbar");
  if (!tb) return;
  const btn = (key, ico, tip, pressed, fn, disabled) => h("button.tb", {
    "aria-label": tip, "data-tip": tip, "data-key": key, "aria-pressed": String(!!pressed), onclick: fn, disabled: disabled ? true : null,
    style: disabled ? { opacity: "0.4" } : null,
  }, icon(ico), key ? h("span.tb-key", key) : null);
  const filterLabel = { all: "Select", faces: "Faces", edges: "Edges" }[S.filter];
  const canCompare = S.model && S.shownV > 1 && !S.readOnlyFile;
  const overlayLabel = { findings: "Findings", measures: "Measures", none: "No overlay" }[S.overlay];
  clear(tb,
    h("button.tb-select", { "data-tip": "Pick filter: faces and edges", onclick: (e) => filterMenu(e.currentTarget), "aria-haspopup": "menu" }, icon("mouse-pointer-2"), filterLabel, icon("chevron-down")),
    h("span.vdivider"),
    btn("M", "ruler", "Measure two points", S.tool === "measure", () => setTool(S.tool === "measure" ? null : "measure")),
    btn("S", "slice", "Section plane", !!S.section, toggleSection),
    btn("P", "map-pin", "Add a note for your AI", S.tool === "pin", () => setTool(S.tool === "pin" ? null : "pin"), !!S.readOnlyFile),
    h("span.vdivider"),
    btn("X", "scan-eye", "X-ray", S.xray, () => toggleFlag("xray")),
    btn("E", "spline", "Edges", S.edges, () => toggleFlag("edges")),
    btn("G", "grid-3x3", "Grid and shadow", S.grid, () => toggleFlag("grid")),
    h("span.vdivider"),
    btn("C", "git-compare", canCompare ? `Compare with v${S.shownV - 1}` : "Compare (needs an earlier version)", S.compare, toggleCompare, !canCompare),
    h("button.tb-select", { "data-tip": "What is painted on the model (one overlay at a time)", onclick: (e) => overlayMenu(e.currentTarget), "aria-haspopup": "menu" }, icon("layers"), overlayLabel, icon("chevron-down")));
}

function filterMenu(anchor) {
  popover(anchor, (el) => {
    for (const [k, label] of [["all", "Faces and edges"], ["faces", "Faces only"], ["edges", "Edges only"]]) {
      put(el, h("button.menu-item", { role: "menuitemradio", "aria-checked": String(S.filter === k), onclick: () => { S.filter = k; closePopover(); renderToolbar(); } }, label));
    }
  });
}

function overlayMenu(anchor) {
  popover(anchor, (el) => {
    for (const [k, label, ico] of [["findings", "Findings", "triangle-alert"], ["measures", "Measures from AI", "ruler"], ["none", "No overlay", "eye-off"]]) {
      put(el, h("button.menu-item", { role: "menuitemradio", "aria-checked": String(S.overlay === k), onclick: () => { S.overlay = k; closePopover(); applyOverlay(); renderToolbar(); renderLegend(); } }, icon(ico), label));
    }
  });
}

function toggleFlag(name) {
  S[name] = !S[name];
  engine.setFlag(name, S[name]);
  renderToolbar();
}

function applyOverlay() {
  if (!engine) return;
  const ov = S.view && S.view.overlay;
  engine.setFindings(S.overlay === "findings" && ov && !S.compare ? ov.findings : null);
  engine.setMeasures(S.overlay === "measures" && S.view ? S.view.measures : null);
  renderMarkers();
  renderLegend();
}

function renderLegend() {
  const lg = $("#legend");
  if (!lg) return;
  clear(lg);
  const ov = S.view && S.view.overlay;
  if (S.compare && S.diff) {
    const d = S.diff;
    const names = (arr) => arr.map((x) => faceLabel(typeof x === "string" ? x : x.name, S.view.faces.get(typeof x === "string" ? x : x.name))).join(", ");
    put(lg, h("h4", icon("git-compare"), `Compare v${S.shownV - 1} ${ARROW} v${S.shownV}`),
      h("div.lg-row", h("span.sw", { style: { background: "var(--m-added)" } }), h("b", `Added ${d.added.length}`)), d.added.length ? h("div.lg-names", names(d.added)) : null,
      h("div.lg-row", h("span.sw", { style: { background: "var(--m-warn)" } }), h("b", `Modified ${d.modified.length}`)),
      d.modified.length ? h("div.lg-names", d.modified.map((m) => `${faceLabel(m.name, S.view.faces.get(m.name))} (${m.dR ? `r ${m.dR > 0 ? "+" : ""}${n(m.dR)} mm` : m.kind === "trimmed" ? `trimmed, area ${m.dA > 0 ? "+" : ""}${(m.dA * 100).toFixed(1)} %` : "moved"})`).join(", ")) : null,
      h("div.lg-row", h("span.sw.dashed"), h("b", d.removed.length ? `Removed ${d.removed.length}` : "Removed material")), h("div.lg-names", "Old surfaces in red, old edges dashed"),
      h("div.lg-row", h("span.sw", { style: { background: "var(--part)", opacity: "0.6" } }), h("span.t2", `Unchanged ${d.unchanged.length}, dimmed`)),
      h("div.lg-foot", h("button.btn.dense", { onclick: toggleBlink, "data-tip": "Show the old and new version in turn", "data-key": "B" }, icon("eye"), S.blink ? `Showing v${S.shownV - 1}` : "Blink"), h("button.btn.ghost.dense", { onclick: toggleCompare }, "Done")));
    lg.classList.remove("hidden");
    return;
  }
  if (S.overlay === "findings" && ov) {
    put(lg, h("h4", icon("triangle-alert"), "Findings", h("span.pill.example", { "data-tip": ov.note }, "example")));
    for (const f of ov.findings) {
      put(lg, h("div.lg-row", h(`span.fbadge.${f.sev}`, { style: { position: "static", margin: "0", width: "16px", height: "16px", fontSize: "10px", boxShadow: "none" } }, f.letter), h("span", f.title), h("span.t3", fmtVal(f.value, f.unit))));
    }
    lg.classList.remove("hidden");
    return;
  }
  if (S.overlay === "measures" && S.view && S.view.measures.length) {
    put(lg, h("h4", icon("ruler"), "Measures from AI"));
    for (const m of S.view.measures.filter((x) => x.from_mm)) put(lg, h("div.lg-row", h("span.sw", { style: { background: "var(--m-ai)", height: "3px" } }), h("span", m.label), h("span.t3", `${n(m.value)} ${m.unit}`)));
    lg.classList.remove("hidden");
    return;
  }
  lg.classList.add("hidden");
}

function renderChips() {
  const host = $("#chips-top");
  if (!host) return;
  clear(host);
  if (S.model && S.shownV < latest() && !S.compare) {
    put(host, h("div.glass.chip-float", icon("history"), `Viewing v${S.shownV} of ${latest()}`, h("button.btn.primary.dense", { onclick: () => showVersion(latest()) }, "Back to latest")));
  }
  if (S.tool === "pin") put(host, h("div.glass.chip-float", icon("map-pin"), "Click the model to place a note", h("span.kbd", "Esc")));
  if (S.tool === "measure") put(host, h("div.glass.chip-float", icon("ruler"), S.measurePts.length === 1 ? "Click a second point" : "Click two points on the model", h("span.kbd", "Esc")));
  if (S.outOfView) put(host, h("div.glass.chip-float", icon("scan"), "The model is out of view", h("button.btn.dense", { onclick: () => fit() }, "Fit")));
}

function renderEmpty() {
  const es = $("#empty-stage");
  if (!es) return;
  if (S.model) { es.classList.add("hidden"); return; }
  const prompts = [
    "Make a wall hook for one 4 mm screw: 40 mm tall, 20 mm wide, the hook 15 mm deep. Check that it prints without supports.",
    "Make a box 80 x 50 x 30 mm with 2 mm walls and a lid that fits.",
    "Make a phone stand that holds a phone at 60 degrees, 70 mm wide.",
  ];
  const live = liveApps().length > 0;
  clear(es, h("div.glass.empty-card",
    h("div.row", { style: { marginBottom: "8px" } }, h("span.sel-ico", { style: { background: "var(--ai-soft)", color: "var(--ai-text)" } }, icon("sparkles"))),
    h("h2", "Ready when your AI is"),
    h("p", live ? `${appLabel()} works in this folder. Paste one of these into it; the first model appears here by itself.` : "Connect an AI app first, then ask it for a part."),
    live ? prompts.map((t) => h("div.prompt-copy", h("span", t), h("button.btn.ghost.icon.dense", { "aria-label": "Copy", "data-tip": "Copy", onclick: async () => { await copyText(t); toast({ ico: "copy", title: "Copied", text: `Paste it into ${appLabel()}.` }); } }, icon("copy")))) : h("button.btn.primary", { onclick: () => go("connect") }, icon("plug"), "Connect your AI")));
  es.classList.remove("hidden");
}

// --- inspector ---------------------------------------------------------------------------------------------------------
function renderInspector() {
  const tabs = $("#tabs");
  const body = $("#tab-body");
  if (!tabs) return;
  const ov = S.view && S.view.overlay;
  const nf = ov ? ov.findings.length : 0;
  const worst = ov ? ov.verdict : null;
  const openNotes = S.notes.filter((x) => x.status !== "done").length;
  if (S.settings) {
    clear(tabs, h("button.tab", { "aria-selected": "true", role: "tab" }, icon("settings"), "Settings"), h("span.spacer"), h("button.btn.ghost.icon.dense", { style: { alignSelf: "center" }, "aria-label": "Close settings", onclick: () => { S.settings = false; renderInspector(); } }, icon("x")));
    renderSettings(body);
    return;
  }
  const tab = (id, label, count, cls) => h("button.tab", { role: "tab", "aria-selected": String(S.tab === id), onclick: () => { S.tab = id; renderInspector(); } }, label, count !== null ? h(`span.count${cls ? "." + cls : ""}`, String(count)) : null);
  clear(tabs,
    tab("selection", "Selection", S.selection.length || null, S.selection.length ? "accent" : null),
    tab("findings", "Findings", nf, worst === "fail" ? "fail" : worst === "warn" ? "warn" : null),
    tab("notes", "Notes", openNotes || null, null));
  clear(body);
  const panel = h("div.tabpanel", { role: "tabpanel" });
  put(body, panel);
  if (S.tab === "selection") renderSelectionTab(panel);
  if (S.tab === "findings") renderFindingsTab(panel);
  if (S.tab === "notes") renderNotesTab(panel);
}

function renderSettings(body) {
  const theme = document.documentElement.dataset.theme;
  const row = (label, ctl, sub) => h("div", { style: { display: "flex", alignItems: "center", gap: "10px", padding: "8px 0", borderBottom: "1px solid var(--border)" } }, h("div", { style: { flex: "1" } }, h("div", label), sub ? h("div.t3.small", sub) : null), ctl);
  const seg = h("div.segmented", ["light", "dark"].map((t) => h("button", { "aria-pressed": String(theme === t), onclick: () => setTheme(t) }, t === "light" ? "Light" : "Dark")));
  clear(body, h("div.tabpanel",
    row("Theme", seg, "Follows your system until you choose"),
    row("Mouse", h("span.pill.outline", "Viewer"), "Left-drag orbits, right-drag pans, wheel zooms to the cursor"),
    row("Units and precision", h("span.pill.outline", "mm, 0.01"), null),
    row("Single-key shortcuts", h("button.switch", { role: "switch", "aria-checked": String(!S.noSingleKeys), onclick: () => { S.noSingleKeys = !S.noSingleKeys; renderInspector(); } }), "F, S, X, 1, 3, 7 ... (WCAG 2.1.4); Esc and Ctrl+K always work"),
    row("Edges", h("button.switch", { role: "switch", "aria-checked": String(S.edges), onclick: () => { toggleFlag("edges"); renderInspector(); } }), "E"),
    row("Grid and shadow", h("button.switch", { role: "switch", "aria-checked": String(S.grid), onclick: () => { toggleFlag("grid"); renderInspector(); } }), "G"),
    row("Check for updates", h("button.switch", { role: "switch", "aria-checked": "true" }), "Desktop app: at start and every 24 h"),
    h("div.t3.small", { style: { marginTop: "8px" } }, `CAD_For_AI viewer prototype ${DOT} engine ${ENGINE}`)));
}

function selFace(s) { return S.view && s && s.kind === "face" ? S.view.faces.get(s.ref) : null; }
function findingsOn(name) { const ov = S.view && S.view.overlay; return ov ? ov.findings.filter((f) => f.faces.includes(name)) : []; }

function aiSeesBox() {
  const read = S.readAt && S.receiptFor === selKey();
  return h(`div.ai-sees${S.flashSees ? ".flash" : ""}`, icon("eye"), h("div",
    h("div", h("b", "Your AI can read this selection."), " Ask it about \"the selected face\" in any AI app."),
    h("div.t2.sees-receipt", { style: { marginTop: "3px" } }, read ? `${appLabel()} read it ${ago((Date.now() - S.readAt) / 1000)}.` : `Saved for ${appLabel()} ${DOT} not read yet.`)));
}

function renderSelectionTab(panel) {
  const sel = S.selection;
  if (!S.view) {
    put(panel, S.model
      ? h("div.hint-empty", h("span.spin"), h("div", h("b", `Reading ${S.model} v${S.shownV}`), " Tessellating for display..."))
      : h("div.hint-empty", icon("mouse-pointer-click"), "No model yet. When your AI saves one, it appears here."));
    return;
  }
  if (!sel.length) {
    put(panel, modelCard());
    put(panel, h("div.hint-empty", icon("mouse-pointer-click"), h("div", h("b", "Click a face, edge or point."), " Your AI will see what you pick. Shift+click adds a second one to measure between them.")));
    return;
  }
  if (sel.length === 1) {
    const s = sel[0];
    if (s.kind === "edge") put(panel, edgeCard(s));
    else put(panel, faceCard(s));
    put(panel, aiSeesBox());
    put(panel, h("div.btnrow",
      h("button.btn.primary.dense", { onclick: () => copyRef(), "data-tip": "Copies the pinned reference your AI understands", "data-key": "Ctrl C" }, icon("copy"), "Copy reference"),
      h("button.btn.dense", { onclick: () => { if (s.kind === "face") engine.fitFaces([s.ref]); else engine.flyTo(s.point.toArray()); }, "data-key": "F", "data-tip": "Zoom to it" }, icon("focus"), "Zoom"),
      h("button.btn.ghost.dense", { onclick: () => setSelection([]), "data-key": "Esc", "data-tip": "Clear the selection" }, "Clear")));
    return;
  }
  for (const s of sel) {
    const f = selFace(s);
    put(panel, h("div.sel-list-item", h("span.sel-ico", { style: { width: "26px", height: "26px" } }, icon(s.kind === "edge" ? "spline" : TYPE_ICON[f ? f.type : "plane"] || "square")),
      h("div", { style: { minWidth: "0", flex: "1" } }, h("div", { style: { fontWeight: "600" } }, s.kind === "edge" ? edgeLabel(s.ref) : faceLabel(s.ref, f)), h("div.mono", { style: { color: "var(--accent-text)", overflowWrap: "anywhere" } }, s.ref))));
  }
  if (sel.length === 2) put(panel, quickMeasure(sel[0], sel[1]));
  put(panel, aiSeesBox());
  put(panel, h("div.btnrow", h("button.btn.primary.dense", { onclick: () => copyRef() }, icon("copy"), "Copy references"), h("button.btn.ghost.dense", { onclick: () => setSelection([]) }, "Clear")));
}

function modelCard() {
  const v = S.view;
  const b = v.bbox;
  const size = [b.max.x - b.min.x, b.max.y - b.min.y, b.max.z - b.min.z];
  const ov = v.overlay;
  const thumb = h("span.mthumb");
  thumbs.render(v, { w: 88, h: 88 }).then((url) => clear(thumb, h("img", { src: url, alt: "" })));
  const hist = v.history || {};
  const card = h("div.mcard",
    h("div.mc-head", thumb, h("div", h("div.mc-title", S.readOnlyFile ? S.readOnlyFile.path.split("/").pop() : v.name),
      h("div.t3.small", S.readOnlyFile ? `plain file ${DOT} mesh ${DOT} read-only` : `v${v.v} ${DOT} ${v.kind === "brep" ? "B-rep" : "mesh"} ${DOT} ${hist.by && hist.by !== "viewer" ? CLIENT_LABEL[hist.by] : "sample"}`)), h("span.spacer"),
      ov ? h(`span.pill.${ov.verdict}`, ov.verdict.toUpperCase()) : null),
    h("dl.props",
      h("dt", "Size"), h("dd", `${n(size[0])} ${TIMES} ${n(size[1])} ${TIMES} ${n(size[2])}`, unit(" mm")),
      h("dt", "Volume"), h("dd", n(v.volume_mm3), unit(` mm${SUP3}`)),
      h("dt", "Area"), h("dd", n(v.area_mm2), unit(` mm${SUP2}`)),
      h("dt", "Faces"), h("dd", `${v.faces.size} named ${DOT} ${v.edges.length} edges`),
      ov ? [h("dt", "Findings"), h("dd", h("span.sev-bar", ov.findings.map((f) => h(`span.pill.soft-${f.sev}`, `${f.letter} ${f.title}`))))] : null));
  if (v.measures && v.measures.length) {
    put(card, h("div.subhead", "Measures from your AI"),
      h("div.measure-list", v.measures.map((m) => h("div.ml", h("span", m.label), h("span.v", n(m.value, m.unit === "mm3" ? 1 : 2), unit(` ${m.unit === "mm3" ? "mm" + SUP3 : m.unit}`))))),
      h("button.btn.dense", { onclick: () => { S.overlay = S.overlay === "measures" ? "findings" : "measures"; applyOverlay(); renderToolbar(); renderInspector(); } }, icon("ruler"), S.overlay === "measures" ? "Hide dimension lines" : "Show as dimension lines"));
  }
  return card;
}

function faceCard(s) {
  const f = selFace(s);
  const label = faceLabel(s.ref, f);
  const props = [];
  if (f) {
    props.push(h("dt", "Type"), h("dd", TYPE_WORD[f.type] || f.type));
    if (f.type === "cyl" && f.radius_mm) {
      if (/hole|inner/.test(f.name)) props.push(h("dt", "Diameter"), h("dd", `${DIAM} ${n(2 * f.radius_mm)}`, unit(" mm")));
      props.push(h("dt", "Radius"), h("dd", n(f.radius_mm), unit(" mm")));
    }
    if (f.type === "torus" && f.radius_mm) props.push(h("dt", "Fillet radius"), h("dd", n(f.radius_mm), unit(" mm")));
    props.push(h("dt", "Area"), h("dd", n(f.area_mm2), unit(` mm${SUP2}`)));
    if (f.normal) props.push(h("dt", "Normal"), h("dd", vec(f.normal, 2)));
    if (f.axis) props.push(h("dt", "Axis"), h("dd", vec(f.axis, 2)));
    props.push(h("dt", "Centroid"), h("dd", vec(f.centroid_mm, 2, " mm")));
    props.push(h("dt", "Clicked at"), h("dd", vec(s.point.toArray(), 2, " mm")));
  }
  const fs = findingsOn(s.ref);
  if (fs.length) props.push(h("dt", "Findings"), h("dd", h("span.sev-bar", fs.map((x) => h(`span.pill.soft-${x.sev}`, `${x.letter} ${x.title}`)))));
  return h("div", { style: { display: "flex", flexDirection: "column", gap: "12px" } },
    h("div.sel-head", h("span.sel-ico", icon(TYPE_ICON[f ? f.type : "plane"] || "square")), h("div", { style: { minWidth: "0" } },
      h("div.sel-title", label),
      h("div.namebox", h("span.mono", s.ref), h("button.btn.ghost.icon", { "aria-label": "Copy name", "data-tip": "Copy name", onclick: async () => { await copyText(s.ref); toast({ ico: "copy", title: "Name copied", text: s.ref }); } }, icon("copy"))))),
    h("dl.props", props));
}

function edgeCard(s) {
  const e = S.view.edges.find((x) => x.name === s.ref);
  const [a, b] = splitTop(s.ref);
  const straight = e && e.points.length === 2;
  return h("div", { style: { display: "flex", flexDirection: "column", gap: "12px" } },
    h("div.sel-head", h("span.sel-ico", icon("spline")), h("div", { style: { minWidth: "0" } },
      h("div.sel-title", edgeLabel(s.ref)),
      h("div.namebox", h("span.mono", s.ref), h("button.btn.ghost.icon", { "aria-label": "Copy name", onclick: async () => { await copyText(s.ref); toast({ ico: "copy", title: "Name copied", text: s.ref }); } }, icon("copy"))))),
    h("dl.props",
      h("dt", "Type"), h("dd", straight ? "line" : "curve"),
      h("dt", "Length"), h("dd", e ? n(e.length_mm) : "-", unit(" mm")),
      h("dt", "Between"), h("dd", faceLabel(a, S.view.faces.get(a)), h("br"), faceLabel(b, S.view.faces.get(b))),
      h("dt", "Clicked at"), h("dd", vec(s.point.toArray(), 2, " mm"))));
}

function quickMeasure(a, b) {
  const pa = a.kind === "face" ? selFace(a).centroid_mm : a.point.toArray();
  const pb = b.kind === "face" ? selFace(b).centroid_mm : b.point.toArray();
  const d = pb.map((x, i) => x - pa[i]);
  const centre = Math.hypot(...d);
  // minimum distance between the two tessellated faces
  const min = a.kind === "face" && b.kind === "face" ? minFaceDistance(selFace(a).geometry, selFace(b).geometry) : centre;
  let angle = null;
  const fa = selFace(a), fb = selFace(b);
  const va = fa && (fa.normal || fa.axis), vb = fb && (fb.normal || fb.axis);
  if (va && vb) {
    const dot = Math.max(-1, Math.min(1, va[0] * vb[0] + va[1] * vb[1] + va[2] * vb[2]));
    angle = Math.acos(dot) * 180 / Math.PI;
  }
  return h("div.qm",
    h("div.subhead", { style: { margin: "0 0 4px" } }, "Quick measure"),
    h("div.qm-big", n(min), h("span.unit", { style: { fontSize: "13px" } }, " mm"), h("span.t3", { style: { fontSize: "12px", fontWeight: "400", marginLeft: "8px" } }, "minimum")),
    h("div.t2.small", `Centres ${n(centre)} mm apart${angle !== null ? `, angle ${n(angle, 1)}${DEG}` : ""}`),
    h("div.qm-grid", h("span", h("span.ax-x", "dX "), n(d[0]), unit(" mm")), h("span", h("span.ax-y", "dY "), n(d[1]), unit(" mm")), h("span", h("span.ax-z", "dZ "), n(d[2]), unit(" mm"))));
}

function renderFindingsTab(panel) {
  const ov = S.view && S.view.overlay;
  if (!ov) {
    put(panel, h("div.hint-empty", icon("list-checks"), h("div", h("b", "No checks yet."), " Ask your AI: ", h("i", "Check this part for 3D printing"))),
      h("div.btnrow", h("button.btn.dense", { onclick: () => askCopy("Check this part for 3D printing") }, icon("copy"), "Copy the prompt")));
    return;
  }
  put(panel, h("div.f-head",
    h("div.row", h("b", ov.op.split("@")[0]), h("span.t3", `on ${ov.model.replace("@", " ")}`), h("span.spacer"), h(`span.pill.${ov.verdict}`, ov.verdict.toUpperCase())),
    h("div.t2.small", ov.context),
    h("div.row", h("span.pill.example", { "data-tip": ov.note }, "example data"), h("span.t3.small", "Real faces and coordinates; values measured on this geometry."))));
  for (const f of ov.findings) {
    const face = S.view.faces.get(f.ref);
    const doc = h("div.fdoc.hidden", FINDING_DOCS[f.code] || "");
    const row = h("div.frow", { role: "button", tabindex: "0", "aria-current": String(S.focusFinding === f.letter), onclick: (e) => { if (e.target.closest("button")) return; focusFinding(f); } },
      h(`span.fl.${f.sev}`, f.letter),
      h("div.fb",
        h("div.ft", f.title, h(`span.sev.${f.sev}`, icon(f.sev === "fail" ? "octagon-x" : "triangle-alert"), f.sev)),
        h("div.fv", h("b", fmtVal(f.value, f.unit)), ` ${f.unit === "mm" && f.value < f.limit ? "<" : ">"} ${fmtVal(f.limit, f.unit)}`, f.area_mm2 ? h("span.t3", ` ${DOT} ${n(f.area_mm2, 1)} mm${SUP2}`) : null),
        h("div.fmeta", h("span.mono", f.code), h("span", "on ", faceLabel(f.ref, face)), h("span", `at ${n(f.at_mm[0])}, ${n(f.at_mm[1])}, ${n(f.at_mm[2])} mm`)),
        h("div.fhint", f.hint),
        doc,
        h("div.btnrow",
          h("button.btn.ghost", { onclick: () => doc.classList.toggle("hidden") }, icon("circle-help"), "Why?"),
          h("button.btn.ghost", { onclick: () => { askCopy(`Fix finding ${f.letter} of ${ov.result}`); selectFindingFaces(f); } }, icon("copy"), "Copy prompt"),
          h("button.btn.ghost", { onclick: () => focusFinding(f) }, icon("crosshair"), "Show"))));
    put(panel, row);
  }
}

function fmtVal(v, u) { return u === "deg" ? `${n(v, 1)}${DEG}` : `${n(v, 2)} ${u}`; }

function focusFinding(f) {
  S.focusFinding = f.letter;
  S.overlay = "findings";
  applyOverlay();
  engine.flyTo(f.at_mm, f.extent_mm, [1, -1.15, 1.1]);
  engine.setGhostExcept(f.faces);
  clearTimeout(S.ghostTimer);
  S.ghostTimer = setTimeout(() => { engine.setGhostExcept(null); }, 2600);
  renderInspector();
  renderToolbar();
  announce(`Finding ${f.letter}: ${f.title}`);
}

function selectFindingFaces(f) {
  setSelection([{ kind: "face", ref: f.ref, point: new Vector3(...f.at_mm), normal: null, finding: f.letter }]);
}

function renderNotesTab(panel) {
  const open = S.notes.filter((x) => x.status === "open").length;
  if (open) put(panel, h("div.row", h("button.btn.dense", { onclick: () => askCopy("Do my open notes", NOTES_SUFFIX), "data-tip": "Copy this prompt for your AI app" }, icon("copy"), `Do my open notes (${open})`)));
  if (!S.notes.length) {
    put(panel, h("div.hint-empty", icon("map-pin"), h("div", "Press ", h("span.kbd", "P"), " and click the model to leave a note for your AI.")));
    return;
  }
  for (const note of [...S.notes].sort((a, b) => b.n - a.n)) {
    const face = S.view && S.view.faces.get(note.ref);
    const status = note.status === "answered" ? h("span.pill.soft-pass", icon("check"), "answered") : note.seen ? h("span.pill.soft-ai", icon("eye"), "seen") : h("span.pill.outline", "open");
    put(panel, h(`div.note${note.status === "answered" ? ".answered" : ""}`,
      h("span.nn", note.status === "answered" ? icon("check") : String(note.n)),
      h("div.nb",
        h("div.ntext", note.text),
        h("div.nmeta", status, h("span", faceLabel(note.ref, face)), h("span", `v${note.v}`), h("span", DOT, " by you"), h("span.t3", ago((Date.now() - note.t) / 1000))),
        note.reply ? h("div.nreply", icon("bot"), h("div", h("b", note.replied_by), ": ", note.reply)) : null,
        h("div.btnrow",
          h("button.btn.ghost.dense", { onclick: () => flyToNote(note) }, icon("crosshair"), "Show"),
          h("button.btn.ghost.dense", { onclick: () => askCopy(`Do note ${note.n}`, NOTES_SUFFIX) }, icon("copy"), "Copy prompt"),
          h("button.btn.ghost.icon.dense", { "aria-label": "Delete note", "data-tip": "Delete note", onclick: () => { S.notes = S.notes.filter((x) => x !== note); renderMarkers(); renderInspector(); } }, icon("trash-2"))))));
  }
}

// --- Ask your AI box ----------------------------------------------------------------------------------------------------
function selKey() { return S.selection.map((s) => s.ref).join("|"); }

function renderAsk() {
  const box = $("#ask");
  if (!box) return;
  clear(box);
  if (!S.view) { box.classList.add("hidden"); return; }
  box.classList.remove("hidden");
  const read = S.readAt && S.receiptFor === selKey() && S.selection.length;
  const receipt = !liveApps().length
    ? h("span.receipt.none", icon("plug"), h("span", "No AI connected"))
    : read ? h("span.receipt", icon("eye"), h("span", `${appLabel()} read this ${ago((Date.now() - S.readAt) / 1000)}`))
        : h("span.receipt.none", icon("eye"), h("span", S.selection.length ? "Your AI can see this" : `${appLabel()} works here`));
  let chips = promptChips(S.selection.map((s) => s.finding ? { kind: "finding", letter: s.finding } : s), S.view);
  if (S.model && S.shownV < latest()) chips = [`Continue from ${S.model} v${S.shownV}`, ...chips.slice(0, 2)];
  const ta = h("textarea.input", { rows: "1", placeholder: S.selection.length ? "Describe a change to it" : "Describe a change", "aria-label": "Prompt for your AI" });
  ta.addEventListener("input", () => { ta.style.height = "auto"; ta.style.height = `${Math.min(96, ta.scrollHeight)}px`; });
  ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); askCopy(ta.value || chips[0]); } });
  put(box,
    h("div.ask-head", icon("sparkles"), h("b", "Ask your AI"), receipt),
    h("div.chips", chips.map((c) => h("button.pchip", { onclick: () => askCopy(c), "data-tip": "Copy this prompt" }, c))),
    h("div.ask-row", ta, h("button.btn.primary", { onclick: () => askCopy(ta.value.trim() || chips[0]), "data-tip": "Copy for your AI app", "data-key": "Ctrl Enter" }, icon("copy"), "Copy")),
    S.copiedAt && Date.now() - S.copiedAt < 2000 ? h("div.copied", icon("check"), `Copied - paste it into ${appLabel()}`) : null);
}

const NOTES_SUFFIX = " (notes in the CAD_For_AI viewer)";
async function askCopy(text, suffix = PROMPT_SUFFIX) {
  const t = text.endsWith(suffix) ? text : text + suffix;
  await copyText(t);
  S.copiedAt = Date.now();
  renderAsk();
  setTimeout(renderAsk, 2100);
  scheduleRead();
}

async function copyRef() {
  if (!S.selection.length) return;
  const refs = S.selection.map((s) => `${S.model}@v${S.shownV}::${s.ref}`).join(", ");
  await copyText(refs);
  toast({ ico: "copy", title: "Reference copied", text: refs });
  scheduleRead();
}

// After a copy the prototype pretends the user pasted it and the AI called viewer.selection.
function scheduleRead() {
  if (!liveApps().length || !S.selection.length) return;
  clearTimeout(S.readTimer);
  const key = selKey();
  S.readTimer = setTimeout(async () => {
    if (selKey() !== key) return;
    await aiCall("viewer.selection", "Sample", 700);
    S.readAt = Date.now();
    S.receiptFor = key;
    S.flashSees = true;
    renderInspector();
    renderAsk();
    S.flashSees = false;
    toast({ kind: "ai", ico: "eye", title: `${appLabel()} read your selection`, text: `${S.selection.map((s) => s.ref).join(", ")} on ${S.model} v${S.shownV}` });
  }, 3200);
}

// --- timeline and status bar ---------------------------------------------------------------------------------------------
function renderTimeline() {
  const tl = $("#timeline");
  if (!tl) return;
  const vs = S.model ? S.versions[S.model] || [] : [];
  if (vs.length < 2 || S.readOnlyFile) { tl.classList.add("hidden"); requestAnimationFrame(() => engine && engine.resize()); return; }
  tl.classList.remove("hidden");
  clear(tl);
  const track = h("div.tl-track", h("div.tl-line"));
  for (const v of vs) {
    const isBase = S.compare && v === S.shownV - 1;
    const item = h(`button.tl-ver${isBase ? ".base" : ""}${S.popV === v ? ".pop" : ""}`, { "aria-current": String(v === S.shownV), "aria-label": `Version ${v}`, onclick: () => showVersion(v) });
    put(track, item);
    loadModel(S.model, v).then((view) => {
      const hist = view.history || {};
      const verdict = view.overlay ? view.overlay.verdict : null;
      clear(item, h(`span.tl-dot${verdict ? "." + verdict : ""}`), h("span.tl-v", `v${v}`),
        h("span.tl-op", hist.by && hist.by !== "viewer" ? h("span.by", CLIENT_MONO[hist.by] || "AI") : null, OP_WORDS[hist.op] || hist.op || ""));
      item.onpointerenter = () => versionTip(item, view);
      item.onpointerleave = () => $("#tip").classList.remove("show");
    });
  }
  S.popV = null;
  put(tl, h("div.tl-label", h("b", S.model), h("span", `${vs.length} versions`)), track,
    h("div.tl-actions",
      h("button.btn.dense" + (S.compare ? ".on" : ""), { onclick: toggleCompare, disabled: S.shownV < 2 ? true : null, "data-tip": "Compare with the previous version", "data-key": "C" }, icon("git-compare"), "Compare"),
      S.compare ? h("button.btn.dense", { onclick: toggleBlink, "data-key": "B", "data-tip": "Blink between the two versions" }, icon("eye"), "Blink") : null));
  requestAnimationFrame(() => engine && engine.resize());
}

async function versionTip(anchor, view) {
  const tip = $("#tip");
  const hist = view.history || {};
  const url = await thumbs.render(view, { w: 320, h: 200 });
  const r = anchor.getBoundingClientRect();
  clear(tip, h("div.tl-thumb", h("img", { src: url, alt: "" })),
    h("div", h("b", `v${view.v} `), OP_WORDS[hist.op] || hist.op, h("span.t3", ` (${hist.op})`)),
    h("div.t2", hist.by && hist.by !== "viewer" ? `by ${CLIENT_LABEL[hist.by]}` : "sample, saved by the viewer", view.overlay ? ` ${DOT} ${view.overlay.verdict}` : ""));
  tip.classList.add("show");
  const tw = tip.offsetWidth, th = tip.offsetHeight;
  tip.style.left = `${Math.max(8, Math.min(innerWidth - tw - 8, r.left + r.width / 2 - tw / 2))}px`;
  tip.style.top = `${r.top - th - 8}px`;
}

function showVersion(v) {
  if (v === S.shownV) return;
  S.shownV = v;
  if (S.compare && v < 2) { S.compare = false; engine.setCompare(null); }
  loadShown(S.compare ? "instant" : "swap");
}

function renderActivity() {
  const el = $("#activity");
  if (!el) return;
  clear(el);
  const a = S.activity;
  if (!a) {
    put(el, icon("activity"), liveApps().length ? `${appLabel()} connected ${DOT} waiting for your AI` : "No AI connected");
    el.classList.remove("working");
    return;
  }
  el.classList.toggle("working", !!a.working);
  if (a.working) put(el, h("span.spin"));
  else put(el, icon(a.ok === false ? "circle-x" : "activity"));
  a.parts.forEach((p, i) => { if (i) put(el, h("span.sep", "|")); put(el, h("span", p)); });
  if (!a.working) put(el, h("span.sep", DOT), h("span.t3", ago((Date.now() - a.t) / 1000)));
}

function setHover(hv) {
  S.hover = hv;
  engine.setHover(hv);
  const lab = $("#hover-label");
  const sb = $("#sb-hover");
  if (!hv || !S.view) {
    lab.classList.remove("show");
    clear(sb, icon("mouse-pointer-2"), h("span", S.view ? "Hover a face to see its name" : ""));
    return;
  }
  let title, sub;
  if (hv.kind === "edge") {
    const e = S.view.edges.find((x) => x.name === hv.ref);
    title = edgeLabel(hv.ref);
    sub = `${e && e.points.length === 2 ? "line" : "curve"} ${DOT} ${n(e ? e.length_mm : 0)} mm`;
  } else {
    const f = S.view.faces.get(hv.ref);
    title = faceLabel(hv.ref, f);
    sub = `${TYPE_WORD[f.type] || f.type} ${DOT} ${sizePhrase(f)}`;
  }
  clear(lab, h("b", title), h("span.mono", hv.ref), h("span.hl-sub", sub));
  const wrap = $("#canvas-wrap").getBoundingClientRect();
  let x = hv.x + 16, y = hv.y + 12;
  lab.classList.add("show");
  const w = lab.offsetWidth;
  if (x + w > wrap.width - 8) x = hv.x - w - 16;
  lab.style.left = `${x}px`;
  lab.style.top = `${y}px`;
  clear(sb, icon(hv.kind === "edge" ? "spline" : "mouse-pointer-2"), h("span", title, " ", DOT, " ", h("span.mono", hv.ref), " ", DOT, " ", sub));
}

// --- pointer ------------------------------------------------------------------------------------------------------------
function onMove(e) {
  if (!S.view) return;
  const p = engine.pick(e.x, e.y, S.tool === "pin" || S.tool === "measure" ? "faces" : S.filter);
  if (!p) { if (S.hover) setHover(null); return; }
  if (S.hover && S.hover.ref === p.ref && S.hover.kind === p.kind) {
    S.hover.x = e.x; S.hover.y = e.y;
    setHover(S.hover);
    return;
  }
  setHover({ kind: p.kind, ref: p.ref, x: e.x, y: e.y });
}

function onClick(e) {
  if (!S.view) return;
  closePopover();
  if (S.tool === "pin") {
    const p = engine.pick(e.x, e.y, "faces");
    if (p) startPin(p);
    return;
  }
  if (S.tool === "measure") {
    const p = engine.pick(e.x, e.y, "faces");
    if (!p) return;
    if (S.measurePts.length >= 2) S.measurePts = [];
    S.measurePts.push(p.point.toArray());
    engine.setPointMeasure(S.measurePts);
    renderMarkers();
    renderChips();
    return;
  }
  const p = engine.pick(e.x, e.y, S.filter);
  if (!p) { if (!e.shift && !e.ctrl) setSelection([]); return; }
  const item = { kind: p.kind, ref: p.ref, point: p.point, normal: p.normal };
  let sel = [...S.selection];
  const idx = sel.findIndex((s) => s.ref === item.ref && s.kind === item.kind);
  if (e.ctrl) { if (idx >= 0) sel.splice(idx, 1); else sel.push(item); } else if (e.shift) { if (idx < 0) sel.push(item); } else sel = [item];
  setSelection(sel);
}

function onDblClick(e) {
  if (!S.view) return;
  const p = engine.hitFace(e.x, e.y);
  if (p) engine.moveTarget(p.point); else fit(true);
}

function setSelection(sel) {
  S.selection = sel;
  engine.setSelection(sel);
  clearTimeout(S.saveTimer);
  S.saveTimer = setTimeout(() => { S.selSavedAt = Date.now(); }, 300); // .cadforai/viewer/selection.json
  if (sel.length) S.tab = "selection";
  S.focusFinding = sel.length && sel[0].finding ? sel[0].finding : null;
  renderInspector();
  renderAsk();
  renderSelBar();
  announce(sel.length ? `Selected ${sel.map((s) => (s.kind === "edge" ? edgeLabel(s.ref) : faceLabel(s.ref, selFace(s)))).join(" and ")}` : "Selection cleared");
}

function fit(all = false) {
  if (!S.view) return;
  const faces = S.selection.filter((s) => s.kind === "face").map((s) => s.ref);
  if (!all && faces.length && !S.fitToggle) { engine.fitFaces(faces); S.fitToggle = true; } else { engine.view("fit"); S.fitToggle = false; }
}

function toggleProjection() {
  const ortho = engine.toggleProjection();
  const b = $("#proj-btn");
  clear(b, icon(ortho ? "square" : "box"));
  b.setAttribute("data-tip", ortho ? "Orthographic (5 for perspective)" : "Perspective (5 for orthographic)");
}

function setTool(t) {
  S.tool = t;
  if (t !== "measure") { S.measurePts = []; engine.setPointMeasure([]); }
  $("#canvas-wrap").classList.toggle("picking", !!t);
  closeDraft();
  renderToolbar();
  renderChips();
  renderMarkers();
}

// --- section ------------------------------------------------------------------------------------------------------------
function toggleSection() {
  if (S.section) { S.section = null; engine.setSection(null); renderSectionPanel(); renderToolbar(); return; }
  const f = S.selection.length && selFace(S.selection[0]);
  if (f && f.type === "plane" && f.normal) {
    S.section = { axis: "face", normal: f.normal.map((x) => -x), point: f.centroid_mm, offset_mm: 1, flip: false, ref: f.name };
  } else {
    const c = S.view.bbox.getCenter(new Vector3());
    S.section = { axis: "z", offset_mm: +c.z.toFixed(2), flip: false };
  }
  applySection();
  renderToolbar();
}

function applySection() {
  engine.setSection(S.section);
  renderSectionPanel();
}

function renderSectionPanel() {
  const host = $("#section-host");
  clear(host);
  if (!S.section) return;
  const s = S.section;
  const b = S.view.bbox;
  const range = s.axis === "face" ? [0, Math.max(b.max.x - b.min.x, b.max.y - b.min.y, b.max.z - b.min.z)] : [b.min[s.axis], b.max[s.axis]];
  const diag = b.min.distanceTo(b.max);
  const step = 10 ** Math.floor(Math.log10(diag / 100));
  const val = h("input.input.sp-val.num", { type: "text", inputmode: "decimal", value: (+s.offset_mm).toFixed(2), "aria-label": "Offset in mm" });
  const slider = h("input", { type: "range", min: String(range[0]), max: String(range[1]), step: String(step), value: String(s.offset_mm), "aria-label": "Section offset" });
  slider.addEventListener("input", () => { s.offset_mm = +slider.value; val.value = (+slider.value).toFixed(2); engine.setSection(s); });
  val.addEventListener("change", () => {
    const x = parseFloat(val.value.replace(",", "."));
    if (Number.isFinite(x)) s.offset_mm = Math.max(range[0], Math.min(range[1], x));
    val.value = s.offset_mm.toFixed(2);
    slider.value = String(s.offset_mm);
    engine.setSection(s);
  });
  const axisBtn = (a, label) => h("button", { "aria-pressed": String(s.axis === a), onclick: () => {
    if (a === "face") return;
    const c = S.view.bbox.getCenter(new Vector3());
    S.section = { axis: a, offset_mm: +c[a].toFixed(2), flip: false };
    applySection();
  } }, label);
  put(host, h("div.glass.section-panel",
    h("div.sp-head", icon("slice"), "Section", h("span.spacer"), h("button.btn.ghost.icon.dense", { "aria-label": "Close section", "data-key": "S", "data-tip": "Close", onclick: toggleSection }, icon("x"))),
    h("div.sp-row", h("div.segmented", axisBtn("x", "X"), axisBtn("y", "Y"), axisBtn("z", "Z"), s.axis === "face" ? axisBtn("face", "Face") : null), h("span.spacer"),
      h("button.btn.dense", { onclick: () => { s.flip = !s.flip; engine.setSection(s); }, "data-tip": "Keep the other side" }, icon("flip-vertical-2"), "Flip")),
    s.axis === "face" ? h("div.t3.small", "On ", h("span.mono", s.ref), ", depth below the face") : null,
    slider,
    h("div.sp-row", h("span.t3.small", s.axis === "face" ? "Depth" : `${s.axis.toUpperCase()} offset`), h("span.spacer"), val, h("span.unit", "mm"))));
}

// --- compare --------------------------------------------------------------------------------------------------------------
async function applyCompare() {
  const base = await loadModel(S.model, S.shownV - 1);
  S.diff = diffModels(base, S.view);
  engine.setCompare(base, S.diff);
  if (S.section) engine.setSection(S.section);
}

async function toggleCompare() {
  if (!S.view || S.shownV < 2) return;
  S.compare = !S.compare;
  S.blink = false;
  if (S.compare) await applyCompare(); else { engine.setCompare(null); S.diff = null; }
  applyOverlay();
  renderToolbar();
  renderTimeline();
  renderLegend();
  renderChips();
}

function toggleBlink() {
  if (!S.compare) return;
  S.blink = !S.blink;
  engine.setBlink(S.blink);
  renderLegend();
}

// --- pins and DOM markers -------------------------------------------------------------------------------------------------
let draft = null;

function startPin(p) {
  closeDraft();
  const at = p.point.toArray().map((x) => +x.toFixed(2));
  const normal = p.normal.toArray().map((x) => +x.toFixed(3));
  const layer = $("#overlay-layer");
  const ta = h("textarea.input", { placeholder: "What should your AI change here?", rows: "2", "aria-label": "Note text" });
  const pin = h("div.pin.draft", h("div.pin-head", h("span.pin-num", String(S.nextNote))));
  const pop = h("div.glass.pin-pop",
    h("div.pp-head", icon("map-pin"), "Note ", S.nextNote, " on ", h("b", faceLabel(p.ref, S.view.faces.get(p.ref)))),
    ta,
    h("div.pp-foot", h("span.t3.small", "Enter saves, Esc cancels"), h("span.spacer"), h("button.btn.dense", { onclick: closeDraft }, "Cancel"), h("button.btn.primary.dense", { onclick: () => save() }, "Save note")));
  const save = () => {
    const text = ta.value.trim();
    if (!text) { ta.focus(); return; }
    S.notes.push({ id: `n${S.nextNote}`, n: S.nextNote, text, ref: p.ref, at_mm: at, normal, v: S.shownV, camera: engine.cameraState(), status: "open", by: "you", t: Date.now(), seen: false, reply: null });
    S.nextNote++;
    closeDraft();
    setTool(null);
    S.tab = "notes";
    renderInspector();
    renderMarkers();
    if (!S.firstPinToasted) {
      S.firstPinToasted = true;
      toast({ kind: "accent", ico: "map-pin", title: "Your first note is saved for your AI", text: "Any AI app reads it with viewer.notes. Ask it: \"Do my open notes\"." });
    }
  };
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); save(); }
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeDraft(); }
  });
  put(layer, pin, pop);
  draft = { pin, pop, at };
  updateOverlays();
  setTimeout(() => ta.focus(), 30);
}

function closeDraft() {
  if (!draft) return;
  draft.pin.remove();
  draft.pop.remove();
  draft = null;
}

function flyToNote(note) {
  if (note.camera) engine.setCamera(note.camera);
  else engine.flyTo(note.at_mm, null, [-1, -1.2, 1.1]);
  setTimeout(() => notePop(note), 450);
}

let notePopEl = null;
function notePop(note) {
  if (notePopEl) notePopEl.remove();
  const face = S.view && S.view.faces.get(note.ref);
  notePopEl = h("div.glass.pin-pop", { dataset: { note: note.id } },
    h("div.pp-head", icon("map-pin"), `Note ${note.n} ${DOT} `, faceLabel(note.ref, face), h("span.spacer"), h("button.btn.ghost.icon.dense", { "aria-label": "Close", onclick: () => { notePopEl.remove(); notePopEl = null; } }, icon("x"))),
    h("div.pp-text", note.text),
    h("div.t3.small", { style: { marginTop: "4px" } }, `${note.status === "answered" ? "Answered" : note.seen ? "Seen by your AI" : "Open"} ${DOT} v${note.v} ${DOT} `, h("span.mono", note.ref)),
    note.reply ? h("div.pp-reply", icon("bot"), h("div", h("b", note.replied_by), ": ", note.reply)) : null);
  put($("#overlay-layer"), notePopEl);
  updateOverlays();
}

function renderMarkers() {
  const layer = $("#overlay-layer");
  if (!layer) return;
  for (const el of $$(".pin:not(.draft), .fbadge, .dimlabel, .measure-pt", layer)) el.remove();
  if (!S.view) return;
  for (const note of S.notes) {
    if (note.status === "done") continue;
    const el = h(`div.pin${note.status === "answered" ? ".answered" : ""}${note.seen ? ".seen" : ""}`, { dataset: { id: note.id }, "data-tip": note.text, onclick: () => notePop(note), role: "button", "aria-label": `Note ${note.n}: ${note.text}` },
      h("div.pin-head", h("span.pin-num", note.status === "answered" ? icon("check") : String(note.n))),
      note.seen && note.status !== "answered" ? h("span.pin-seen", icon("check")) : null);
    el._p = note.at_mm;
    el._n = note.normal;
    put(layer, el);
  }
  const ov = S.view.overlay;
  if (S.overlay === "findings" && ov && !S.compare) {
    for (const f of ov.findings) {
      const el = h(`div.fbadge.${f.sev}`, { "data-tip": `${f.letter}: ${f.title}, ${fmtVal(f.value, f.unit)}`, role: "button", "aria-label": `Finding ${f.letter}`, onclick: () => { S.tab = "findings"; focusFinding(f); } }, f.letter);
      el._p = f.at_mm;
      put(layer, el);
    }
  }
  if (S.overlay === "measures") {
    for (const m of S.view.measures.filter((x) => x.from_mm)) {
      const a = m.from_mm.map((x, i) => x + (m.offset_mm ? m.offset_mm[i] : 0)), b = m.to_mm.map((x, i) => x + (m.offset_mm ? m.offset_mm[i] : 0));
      const el = h("div.dimlabel", { "data-tip": `${m.label} (${m.op})` }, `${m.key === "hole_d" ? DIAM + " " : ""}${n(m.value)} mm`);
      el.style.pointerEvents = "auto";
      el._p = a.map((x, i) => (x + b[i]) / 2);
      el._always = true;
      put(layer, el);
    }
  }
  if (S.measurePts.length) {
    for (const p of S.measurePts) { const el = h("div.measure-pt"); el._p = p; el._always = true; put(layer, el); }
    if (S.measurePts.length === 2) {
      const [a, b] = S.measurePts;
      const d = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);
      const el = h("div.dimlabel", { style: { color: "var(--accent-text)", borderColor: "var(--accent)" } }, `${n(d)} mm`);
      el._p = a.map((x, i) => (x + b[i]) / 2);
      el._always = true;
      put(layer, el);
    }
  }
  updateOverlays();
}

function updateOverlays() {
  const layer = $("#overlay-layer");
  if (!layer || !engine || !S.view) return;
  for (const el of layer.children) {
    let p = el._p;
    if (el === (draft && draft.pin)) p = draft.at;
    if (el === (draft && draft.pop)) p = draft.at;
    if (el === notePopEl) { const note = S.notes.find((x) => x.id === el.dataset.note); p = note && note.at_mm; }
    if (el.classList.contains("glowtag")) p = el._p;
    if (!p) continue;
    const s = engine.project(p);
    if (!s || (!el.classList.contains("pin-pop") && engine.clipped(p))) { el.style.visibility = "hidden"; continue; }
    el.style.visibility = "visible";
    const at = `translate(${Math.round(s.x)}px, ${Math.round(s.y)}px)`;
    if (el.classList.contains("pin-pop")) el.style.transform = `translate(${Math.round(s.x + 18)}px, ${Math.round(s.y - 34)}px)`;
    else if (el.classList.contains("dimlabel")) el.style.transform = `${at} translate(-50%, -50%)`;
    else if (el.classList.contains("glowtag")) el.style.transform = `${at} translate(-50%, -150%)`;
    else el.style.transform = at;
    if (!el._always && (el.classList.contains("pin") || el.classList.contains("fbadge"))) {
      el.classList.toggle("away", engine.occluded(p, el._n));
    }
  }
  // Fit chip when no part of the model is in view
  const b = S.view.bbox;
  let inView = false;
  for (let i = 0; i < 8 && !inView; i++) {
    const s = engine.project([i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z]);
    if (s && s.x > 0 && s.y > 0 && s.x < engine.size.w && s.y < engine.size.h) inView = true;
  }
  if (S.outOfView !== !inView) { S.outOfView = !inView; renderChips(); }
}

// --- the simulated AI ------------------------------------------------------------------------------------------------------
async function aiCall(op, model, ms) {
  S.ai = { working: true, label: `${OP_WORDS[op] || op}` };
  S.activity = { working: true, parts: [appLabel(), `${OP_WORDS[op] || op} (${op})`, model], t: Date.now() };
  renderAIChip();
  renderActivity();
  $("#live").classList.add("updating");
  $("#live-text").textContent = "AI working";
  await new Promise((r) => setTimeout(r, ms));
  S.ai = { working: false, label: null };
  S.activity = { working: false, ok: true, parts: [appLabel(), `${op}`, model, "done"], t: Date.now() };
  $("#live").classList.remove("updating");
  $("#live-text").textContent = "Watching";
  renderAIChip();
  renderActivity();
}

async function simulateAIEdit() {
  if (S.demoRunning) return;
  if (S.demoDone) { toast({ ico: "info", title: "v3 already arrived", text: "Use Reset demo in the prototype menu to run it again." }); return; }
  if (!S.project || S.project.id !== "sample") { go("viewer/sample"); await new Promise((r) => setTimeout(r, 900)); }
  if (S.model !== "bracket") switchModel("bracket");
  S.demoRunning = true;
  renderDock();
  const note = S.notes.find((x) => x.id === "n1");
  await aiCall("viewer.notes", "Sample", 900);
  if (note) { note.seen = true; renderMarkers(); renderInspector(); }
  await aiCall("part.fillet", "bracket", 1400);
  // model event: "Updating bracket"; export; then swap once no pointer button is down
  $("#progress-line").classList.add("on");
  $("#live").classList.add("updating");
  $("#live-text").textContent = "Updating bracket";
  const v3 = await loadModel("bracket", 3);
  await new Promise((r) => setTimeout(r, 450));
  while (S.pointerDown || (S.lastInput && Date.now() - S.lastInput < 1000)) await new Promise((r) => setTimeout(r, 120));
  $("#progress-line").classList.remove("on");
  $("#live").classList.remove("updating");
  $("#live-text").textContent = "Watching";
  S.versions.bracket = [1, 2, 3];
  S.demoDone = true;
  S.popV = 3;
  const prevShown = S.shownV;
  const base = await loadModel("bracket", 2);
  const d = diffModels(base, v3);
  const changed = [...d.added, ...d.modified.map((m) => m.name)];
  if (prevShown === 2) {
    S.loadToken++;
    S.shownV = 3;
    S.view = v3;
    engine.show(v3, { mode: "swap", glow: glowWeights(d) });
    if (S.compare) await applyCompare();
    applyOverlay();
    S.selection = S.selection.filter((s) => s.kind !== "face" || v3.faces.has(s.ref));
    engine.setSelection(S.selection);
    showGlowTag(v3, changed);
  }
  S.activity = { working: false, ok: true, parts: [`bracket v2 ${ARROW} v3`, "part.fillet", `${changed.length} faces changed`], t: Date.now() };
  renderViewer();
  announce("New version: bracket v3");
  await new Promise((r) => setTimeout(r, 700));
  await aiCall("report.card", "bracket", 900);
  S.activity = { working: false, ok: true, parts: [`bracket v3`, "report.card", `verdict warn ${ARROW} fail`], t: Date.now() };
  renderActivity();
  renderProjectPanel();
  toast({
    kind: "fail", ico: "octagon-x", title: "bracket v3 got worse: FAIL",
    text: "Thin wall: 7.00 mm left at the top, below the 8.00 mm minimum (finding B).",
    actions: [{ label: "Show", run: () => { if (S.shownV !== 3) showVersion(3); S.tab = "findings"; const f = v3.overlay.findings.find((x) => x.letter === "B"); setTimeout(() => focusFinding(f), 300); } }],
  });
  await new Promise((r) => setTimeout(r, 900));
  await aiCall("viewer.notes", "Sample", 700);
  if (note) {
    note.status = "answered";
    note.reply = "Rounded the top edge of the hole with r 2 mm (v3). The wall to side E is now 7 mm; say if a 1 mm fillet is better.";
    note.replied_by = appLabel();
  }
  renderMarkers();
  renderInspector();
  toast({ kind: "ai", ico: "message-square-text", title: `${appLabel()} answered note 1`, text: "Rounded the top edge of the hole with r 2 mm (v3).", actions: [{ label: "Show", run: () => { S.tab = "notes"; renderInspector(); if (note) flyToNote(note); } }] });
  S.demoRunning = false;
  renderDock();
}

// AI glow: added and changed faces at full strength, trimmed ones (same surface, new boundary) lightly
function glowWeights(d) {
  const w = {};
  for (const n of d.added) w[n] = 1;
  for (const m of d.modified) w[m.name] = m.kind === "trimmed" ? 0.2 : 1;
  return w;
}

function showGlowTag(view, changed) {
  const f = view.faces.get(changed[0]);
  if (!f) return;
  const tag = h("div.glowtag", `Changed by ${appLabel()}`);
  tag._p = f.centroid_mm;
  put($("#overlay-layer"), tag);
  updateOverlays();
  setTimeout(() => tag.remove(), 2100);
}

function resetDemo() {
  S.demoDone = false;
  S.demoRunning = false;
  S.readAt = null;
  S.activity = null;
  S.overlay = "findings";
  S.project = null;
  go("viewer/sample");
  toast({ ico: "rotate-ccw", title: "Demo reset", text: "bracket is back at v2 with one open note." });
}

// --- prototype dock ---------------------------------------------------------------------------------------
function renderDock() {
  const dock = $("#proto-dock");
  if (!dock) return;
  dock.classList.toggle("home", S.screen !== "viewer");
  const open = dock.dataset.open === "1";
  clear(dock);
  if (open) {
    const theme = document.documentElement.dataset.theme;
    put(dock, h("div.glass.pd-menu",
      h("div.pd-h", "Prototype: simulated parts"),
      h("button.menu-item", { onclick: () => { toggleDock(false); simulateAIEdit(); }, disabled: S.demoRunning ? true : null }, icon("sparkles"), S.demoDone ? "AI edit done (v3 arrived)" : "Simulate AI edit: v3 arrives", h("span.kbd", "N")),
      h("button.menu-item", { onclick: () => { toggleDock(false); if (!S.selection.length) { toast({ ico: "mouse-pointer-click", title: "Select a face first", text: "Then the AI can read it." }); return; } scheduleRead(); } }, icon("eye"), "AI reads my selection"),
      h("button.menu-item", { onclick: () => { toggleDock(false); resetDemo(); } }, icon("rotate-ccw"), "Reset demo"),
      h("div.pd-h", "Screens"),
      h("button.menu-item", { onclick: () => { toggleDock(false); go("home"); } }, icon("house"), "Home"),
      h("button.menu-item", { onclick: () => { toggleDock(false); go("viewer/sample"); } }, icon("box"), "Viewer (sample project)"),
      h("button.menu-item", { onclick: () => { toggleDock(false); go("connect"); } }, icon("plug"), "Connect your AI"),
      h("div.pd-h", "Theme"),
      h("div.segmented", ["light", "dark"].map((t) => h("button", { "aria-pressed": String(theme === t), onclick: () => setTheme(t) }, t === "light" ? "Light" : "Dark")))));
  }
  put(dock, h("button.pd-btn", { onclick: () => toggleDock(!open), "aria-expanded": String(open), "data-tip": "Controls that simulate the engine and the AI" }, icon("flask-conical"), "Prototype"));
}

function toggleDock(open) {
  $("#proto-dock").dataset.open = open ? "1" : "0";
  renderDock();
}

// --- keyboard ---------------------------------------------------------------------------------------------------------------
function onKey(e) {
  const inField = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable;
  if (e.key === "Escape") {
    if (closePopover()) return;
    if ($("#proto-dock").dataset.open === "1") { toggleDock(false); return; }
    if (draft) { closeDraft(); return; }
    if (S.tool) { setTool(null); return; }
    if (S.compare) { toggleCompare(); return; }
    if (S.selection.length && S.screen === "viewer") { setSelection([]); return; }
    return;
  }
  if (inField) return;
  if (S.screen !== "viewer" || !engine) return;
  if (e.key === "Shift") { engine.setShiftPan(true); return; }
  if (e.ctrlKey && e.key === "\\") { S.focus = !S.focus; applyPanels(); return; }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "c") {
    const canvasFocused = document.activeElement === $("#canvas-wrap");
    if (canvasFocused && S.selection.length && !String(window.getSelection())) { e.preventDefault(); copyRef(); }
    return;
  }
  if (e.ctrlKey || e.metaKey || e.altKey && !e.key.startsWith("Arrow")) return;
  if (S.noSingleKeys && !e.key.startsWith("Arrow")) return;
  const k = e.key;
  const views = { 1: "front", 3: "right", 7: "top" };
  const opposite = { front: "back", right: "left", top: "bottom" };
  if (views[k]) {
    const v = S.lastKeyView === views[k] ? opposite[views[k]] : views[k];
    S.lastKeyView = v === views[k] ? v : null;
    engine.view(v);
    return;
  }
  const act = {
    0: () => engine.view("iso"), 5: toggleProjection, f: () => fit(), F: () => fit(),
    x: () => toggleFlag("xray"), e: () => toggleFlag("edges"), g: () => toggleFlag("grid"),
    s: toggleSection, m: () => setTool(S.tool === "measure" ? null : "measure"), p: () => { if (!S.readOnlyFile) setTool(S.tool === "pin" ? null : "pin"); },
    c: toggleCompare, b: toggleBlink, "[": () => { if (S.shownV > 1) showVersion(S.shownV - 1); }, "]": () => { if (S.shownV < latest()) showVersion(S.shownV + 1); },
    n: simulateAIEdit, "?": shortcutSheet,
  };
  if (k.startsWith("Arrow")) {
    const deg = e.shiftKey ? 90 : e.altKey ? 5 : 15;
    const d = { ArrowLeft: [deg, 0], ArrowRight: [-deg, 0], ArrowUp: [0, deg], ArrowDown: [0, -deg] }[k];
    if (document.activeElement === $("#canvas-wrap")) { e.preventDefault(); engine.orbitBy(d[0], d[1]); }
    return;
  }
  const fn = act[k] || act[k.toLowerCase()];
  if (fn) { e.preventDefault(); fn(); }
}

function shortcutSheet() {
  const keys = [
    ["Orbit / pan / zoom", ["Left drag", "Right drag", "Wheel"]], ["Fit selection, again fit all", ["F"]], ["Home view", ["0"]],
    ["Front / right / top (again: opposite)", ["1", "3", "7"]], ["Perspective or orthographic", ["5"]], ["Orbit 15 deg (90, 5)", ["Arrows", "Shift", "Alt"]],
    ["X-ray / edges / grid", ["X", "E", "G"]], ["Section / measure / note pin", ["S", "M", "P"]], ["Compare / blink", ["C", "B"]],
    ["Previous / next version", ["[", "]"]], ["Copy the selection's names", ["Ctrl C"]], ["Leave the tool, then clear", ["Esc"]],
    ["Focus mode", ["Ctrl \\"]], ["This sheet", ["?"]],
  ];
  sheet((box, close) => {
    put(box, h("div.sheet-head", h("h2", "Keyboard and mouse")),
      h("div.keys-grid", keys.map(([label, ks]) => h("div.k", h("span", label), h("span", ks.map((x) => h("span.kbd", x)))))),
      h("div.sheet-foot", h("span.t3.small", "Single keys do nothing while you type in a field."), h("span.spacer"), h("button.btn.primary", { onclick: close }, "Close")));
  }, "keys-sheet");
}

function announce(text) {
  const a = $("#announcer");
  if (a) a.textContent = text;
}

// periodic refresh of relative times ("12 s ago")
setInterval(() => {
  if (S.screen !== "viewer") return;
  renderActivity();
  if (S.readAt) {
    renderAsk();
    const r = $(".sees-receipt");
    if (r && S.receiptFor === selKey()) r.textContent = `${appLabel()} read it ${ago((Date.now() - S.readAt) / 1000)}.`;
  }
}, 5000);

// --- test API (window.__viewer, read-only) ---------------------------------------------------------------------
function testApi() {
  return Object.freeze({
    build: "prototype",
    idle: () => !S.demoRunning && engine ? engine.anims.size === 0 : true,
    state: () => ({
      screen: S.screen,
      folder: S.project ? S.project.path : null,
      model: S.model, shown_v: S.shownV, versions: S.model ? S.versions[S.model] : [],
      selection: S.selection.map((s) => ({ kind: s.kind, ref: `${S.model}@v${S.shownV}::${s.ref}` })),
      pins: S.notes.map((x) => ({ id: x.id, ref: x.ref, status: x.status, at_mm: x.at_mm })),
      section: S.section ? { axis: S.section.axis, offset_mm: S.section.offset_mm, flip: S.section.flip } : null,
      compare: S.compare, overlay: S.overlay,
      camera: engine ? engine.cameraState() : null,
      faces: S.view ? [...S.view.faces.keys()] : [],
    }),
    project: (p) => (engine ? engine.project(p) : null),
    pick: (x, y) => { const p = engine && engine.pick(x, y); return p ? { kind: p.kind, ref: p.ref, point: p.point.toArray() } : null; },
  });
}

// --- deep links to states: index.html?scene=<name>[&theme=dark] ---------------
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(fn, ms = 12000) { const t = Date.now(); while (!fn() && Date.now() - t < ms) await wait(40); }

function hoverAt(p) {
  const s = engine.project(p);
  if (!s) return;
  const hit = engine.pick(s.x, s.y, "faces");
  if (hit) setHover({ kind: hit.kind, ref: hit.ref, x: s.x, y: s.y });
}

async function arriveV3({ hold = 1500, toastMs = 6000 } = {}) {
  const v3 = await loadModel("bracket", 3);
  const base = await loadModel("bracket", 2);
  const d = diffModels(base, v3);
  const changed = [...d.added, ...d.modified.map((m) => m.name)];
  S.versions.bracket = [1, 2, 3];
  S.demoDone = true;
  S.loadToken++;
  S.shownV = 3;
  S.view = v3;
  engine.show(v3, { mode: "swap", glow: glowWeights(d) });
  if (hold > 1500) engine.glow(glowWeights(d), hold);
  applyOverlay();
  const note = S.notes.find((x) => x.id === "n1");
  if (note) {
    note.seen = true;
    note.status = "answered";
    note.reply = "Rounded the top edge of the hole with r 2 mm (v3). The wall to side E is now 7 mm; say if a 1 mm fillet is better.";
    note.replied_by = appLabel();
  }
  S.activity = { working: false, ok: true, parts: [`bracket v2 ${ARROW} v3`, "part.fillet", `${changed.length} faces changed`, `report: warn ${ARROW} fail`], t: Date.now() };
  renderViewer();
  renderMarkers();
  if (toastMs) {
    toast({ kind: "fail", ico: "octagon-x", title: "bracket v3 got worse: FAIL", text: "Thin wall: 7.00 mm left at the top, below the 8.00 mm minimum (finding B).", actions: [{ label: "Show", run: () => {} }], ms: toastMs });
    toast({ kind: "ai", ico: "message-square-text", title: `${appLabel()} answered note 1`, text: "Rounded the top edge of the hole with r 2 mm (v3).", actions: [{ label: "Show", run: () => {} }], ms: toastMs });
  }
  return changed;
}

async function runScene() {
  const q = new URLSearchParams(location.search);
  if (q.get("theme")) setTheme(q.get("theme"));
  const scene = q.get("scene");
  if (!scene) return;
  if (scene === "home") { go("home"); return; }
  if (scene === "connect" || scene === "connect-details") {
    go("connect");
    await wait(80);
    if (scene === "connect-details") { const b = $$(".app-card .ac-more .btn")[0]; if (b) b.click(); }
    return;
  }
  if (scene === "empty") { go("viewer/deskhook"); return; }
  if (scene === "readonly") { openFile(sampleProject, sampleProject.files[0]); return; }
  if (S.screen !== "viewer" || !S.project || S.project.id !== "sample") go("viewer/sample");
  await until(() => engine && S.view && S.view.name === "bracket");
  await wait(1100);
  const hole = [10.76, 4.24, 6.5];
  if (scene === "hover") hoverAt(hole);
  if (scene === "selected" || scene === "selected-read") {
    setSelection([{ kind: "face", ref: "hole.wall[0]", point: new Vector3(...hole), normal: new Vector3(0.707, -0.707, 0) }]);
    if (scene === "selected-read") { S.readAt = Date.now() - 12000; S.receiptFor = selKey(); renderInspector(); renderAsk(); }
    hoverAt([-14, 9, 8]);
  }
  if (scene === "two") {
    setSelection([
      { kind: "face", ref: "hole.wall[0]", point: new Vector3(...hole), normal: new Vector3(0.707, -0.707, 0) },
      { kind: "face", ref: "plate.side[e]", point: new Vector3(30, -8, 4), normal: new Vector3(1, 0, 0) },
    ]);
  }
  if (scene === "pin") {
    setTool("pin");
    startPin({ kind: "face", ref: "plate.end", point: new Vector3(-16, 9, 8), normal: new Vector3(0, 0, 1) });
    await wait(60);
    const ta = $(".pin-pop textarea");
    if (ta) ta.value = "Make this corner 5 mm thicker";
  }
  if (scene === "findings") {
    S.tab = "findings";
    const f = S.view.overlay.findings.find((x) => x.letter === "B");
    focusFinding(f);
  }
  if (scene === "measures") { S.overlay = "measures"; applyOverlay(); renderToolbar(); renderInspector(); }
  if (scene === "xray") toggleFlag("xray");
  if (scene === "section") {
    S.section = { axis: "y", offset_mm: 0, flip: false };
    applySection();
    renderToolbar();
    engine.view([0.55, -1, 0.75]);
  }
  if (scene === "arrived") {
    await arriveV3({ hold: 600000, toastMs: 600000 });
    S.ai = { working: true, label: "Check the part" };
    S.activity = { working: true, parts: [appLabel(), "Check the part (report.card)", "bracket"], t: Date.now() };
    renderAIChip();
    renderActivity();
  }
  if (scene === "compare" || scene === "compare-blink") {
    await arriveV3({ hold: 1, toastMs: 0 });
    await wait(400);
    await toggleCompare();
    engine.view([1, -1.2, 1.25], { box: new (S.view.bbox.constructor)(new Vector3(4, -9, 0), new Vector3(26, 9, 8)) });
    if (scene === "compare-blink") toggleBlink();
  }
  if (scene === "old") { showVersion(1); }
  // settle: one synchronous frame so the canvas and the DOM markers agree in a screenshot
  for (let i = 0; i < 3; i++) {
    await wait(350);
    engine.ctl.update(1);
    engine.render();
    updateOverlays();
  }
}

boot();

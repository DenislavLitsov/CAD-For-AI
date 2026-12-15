"use strict";
const api = window.cadforaiDesktop;
const byId = (id) => document.getElementById(id);
let state;
let busy = false;
let bundled = false;
let generation = 0;
const notice = (text) => {
  byId("notice").textContent = text;
};
function panel(visible) {
  byId("engine").hidden = !visible;
  byId("manage").setAttribute("aria-expanded", String(visible));
  if (visible) byId("engine").scrollIntoView({ block: "nearest" });
}
function creation(visible) {
  if (visible && !state?.create) {
    panel(true);
    return;
  }
  byId("new-project").hidden = !visible;
  byId("new").setAttribute("aria-expanded", String(visible));
  if (visible) byId("name").focus();
  else byId("new").focus();
}

function controls() {
  const valid = state?.kit && /^[a-f0-9]{64}$/i.test(byId("checksum").value.trim());
  byId("checksum").disabled = busy;
  byId("client").disabled = busy;
  for (const button of document.querySelectorAll("button")) {
    button.disabled =
      busy ||
      (button.hasAttribute("data-client") && !state?.ready) ||
      (button.hasAttribute("data-engine") && !state?.ready) ||
      (["inspect", "repair"].includes(button.id) && !valid) ||
      (button.id === "install" && !(valid && (state?.managed || state?.python || bundled))) ||
      (["sample", "new"].includes(button.id) && !state?.create) ||
      (!!state?.override && ["choose-engine", "rollback", "install", "repair"].includes(button.dataset.action)) ||
      button.classList.contains("missing");
  }
}

function showRequirements(result) {
  bundled = !!result.runtime && !state?.python;
  byId("interpreter").hidden = state?.managed || bundled;
  const mib = (bytes) => Math.ceil(bytes / 2 ** 20).toLocaleString() + " MiB";
  const system = { win32: "Windows", darwin: "macOS", linux: "Linux" }[result.platform] || result.platform;
  byId("verified").textContent = "Verified " + result.wheels + " wheels for engine " + result.version;
  byId("space").textContent =
    system +
    " " +
    result.arch +
    " · " +
    mib(result.total) +
    " package · " +
    mib(result.required) +
    " required space available";
  const required = "Python " + result.python + " " + result.arch;
  byId("runtime").textContent =
    result.launcher === "reuse"
      ? "Setup will use the existing launcher. This package requires " + required + "."
      : bundled
        ? "Includes Python " +
          result.runtime +
          ". Setup will verify and copy it for this app only. No separate Python installation is needed."
        : (result.launcher === "upgrade"
            ? "Review the launcher change and choose " + required + " during installation."
            : "Choose " + required + " with venv and ensurepip.") +
          " Setup tests the interpreter after approval." +
          (result.hint ? " Check this suggested path before using it." : "");
  byId("suggestion").textContent = result.hint || "";
  byId("repair-row").hidden = !result.sameVersion;
  byId("requirements").hidden = false;
  byId("requirements").scrollIntoView({ block: "nearest" });
}

async function refresh(request) {
  const tick = ++generation;
  const result = await api.run("state");
  if (tick !== generation || !result.ok) return;
  state = result.value;
  byId("connections").hidden = !state.ready;
  byId("slicers").hidden = !state.ready;
  byId("older").hidden = !state.canArchive;
  byId("release").textContent = state.release;
  byId("connection").textContent = state.connection;
  byId("kit").textContent = state.kit || "Select the folder containing cadforai-install.json";
  byId("interpreter").hidden = state.managed || bundled;
  byId("python").textContent = state.python || "Use a matching Python installation with venv and ensurepip.";
  byId("parent").textContent = state.projectsDir;
  byId("retry").hidden = !state.retry;
  byId("rollback").hidden = !state.rollback;
  if (state.rollback) byId("rollback").textContent = "Restore engine " + state.rollback + "…";
  const list = byId("recent");
  const rows = state.items.map((row) => {
    const li = document.createElement("li"),
      button = document.createElement("button");
    const title = document.createElement("span"),
      path = document.createElement("bdi");
    title.textContent = row.name;
    path.textContent = row.path;
    path.dir = "ltr";
    title.append(path);
    button.append(title);
    button.title = row.path;
    if (!row.available || row.pinned) {
      const badge = document.createElement("small");
      badge.textContent = row.available ? "Pinned" : "Folder moved";
      button.append(badge);
    }
    button.classList.toggle("missing", !row.available);
    button.onclick = () => run("recent", row.id);
    li.append(button);
    return li;
  });
  list.replaceChildren(...rows);
  byId("empty").textContent = rows.length
    ? ""
    : !state.ready
      ? "Set up an engine to open a project."
      : !state.create
        ? "This engine does not support recent projects. Choose Open folder or install a newer engine."
        : "Folders you open will appear here. Single files stay out of this list.";
  controls();
  if ((!state.ready && byId("engine").hidden) || request === "engine") panel(true);
  if (request === "new") creation(true);
}

async function run(action, value = "") {
  if (busy) return;
  busy = true;
  controls();
  byId("warning").textContent = "";
  notice("");
  const progress = byId("engine").querySelector("progress");
  if (["inspect-kit", "install", "repair", "rollback", "choose-engine"].includes(action))
    byId("requirements").hidden = true;
  try {
    const response = await api.run(action, value);
    if (!response.ok) {
      byId("warning").textContent = response.message;
      byId("warning").scrollIntoView({ block: "nearest" });
    } else {
      if (action === "choose-kit" && response.value === "selected") {
        bundled = false;
        byId("checksum").value = "";
        byId("requirements").hidden = true;
      }
      if (action === "inspect-kit") {
        notice("");
        showRequirements(response.value);
      } else if (response.value !== "selected") notice(response.value || "");
      if (action === "create") {
        creation(false);
        byId("name").value = "";
      }
    }
    if (action !== "inspect-kit") await refresh();
    if (action === "repair" && response.ok) byId("notice").scrollIntoView({ block: "nearest" });
  } catch {
    byId("warning").textContent =
      "The desktop service could not complete this action. Reopen Projects and try again.";
  } finally {
    busy = false;
    progress.hidden = true;
    controls();
  }
}

byId("manage").onclick = () => panel(byId("engine").hidden);

function slicerCard(item) {
  const card = document.createElement("section");
  const title = document.createElement("strong");
  title.textContent = item.name + (item.version ? " " + item.version : "");
  const info = document.createElement("p");
  info.textContent = {
    default: "Using standard installation locations.",
    external: "The launch environment selects this slicer. Remove the override to change it here.",
    invalid: "The saved selection is unreadable. Review it again before slicing.",
    changed: "The selected program has changed or moved. Review it again before slicing.",
    paired: item.tested ? "Verified local selection." : "This version is outside the tested range.",
  }[item.state];
  if (item.state === "changed" || item.state === "invalid") info.className = "missing";
  card.append(title, info);
  if (item.file) {
    const path = document.createElement("bdi");
    path.dir = "ltr";
    path.textContent = item.file;
    card.append(path);
  }
  if (item.state !== "external") {
    const actions = document.createElement("div");
    actions.className = "actions";
    const choose = document.createElement("button");
    choose.textContent = "Choose " + item.name + "…";
    choose.onclick = () => void slicers("choose-slicer", item.id);
    actions.append(choose);
    if (item.state !== "default") {
      const forget = document.createElement("button");
      forget.textContent = "Forget " + item.name + "…";
      forget.onclick = () => void slicers("forget-slicer", item.id);
      actions.append(forget);
    }
    card.append(actions);
  }
  return card;
}

async function slicers(action, id) {
  if (busy || !state?.ready) return;
  busy = true;
  controls();
  const alert = byId("slicer-error"),
    status = byId("slicer-status");
  alert.textContent = "";
  status.textContent =
    action === "choose-slicer" ? "Review the selected file. A local test can take up to two minutes." : "";
  try {
    if (action) {
      const reply = await api.run(action, id);
      status.textContent = reply.ok ? reply.value : "";
      if (!reply.ok) alert.textContent = reply.message;
    }
    const result = await api.run("slicers");
    if (result.ok) byId("slicer-list").replaceChildren(...result.value.map(slicerCard));
    else alert.textContent = result.message;
    if (action) (alert.textContent ? alert : status).scrollIntoView({ block: "nearest" });
  } catch {
    alert.textContent = "Cannot check the selected program. Check the CAD engine and retry.";
  } finally {
    busy = false;
    controls();
  }
}
byId("local-slicers").ontoggle = () => {
  if (byId("local-slicers").open) void slicers();
};

let waiting;
function renderClient(info) {
  const client = byId("client").value;
  const connection = {
    connected: "Connected",
    waiting: "Server started. Waiting for the first client request.",
    restart: "Restart the client to apply the new settings.",
    not_seen: "No recent connection.",
  }[info.state];
  const description = info.scripts
    ? "CAD connection saved. Python scripts are allowed."
    : info.entry === "foreign"
      ? "Another entry uses this name. Review it in your client."
      : info.entry === "unavailable"
        ? "Settings are unavailable. Review them in your client."
        : info.method === "manual"
          ? "Copy settings into your client."
          : !info.installed
            ? "Start this app once, then check again or copy settings."
            : info.method === "command"
              ? "Claude Code manages its own user settings."
              : info.entry === "different"
                ? "The current settings differ from the default connection."
                : info.entry === "managed"
                  ? "CAD connection saved. Python scripts are off."
                  : "Ready for setup.";
  const active = info.sessions.map((item) =>
    [
      item.folder === "here"
        ? "Using the viewer folder"
        : item.folder === "elsewhere"
          ? "Using another folder"
          : "No active viewer folder",
      item.mode === "pinned" ? "pinned" : item.mode === "following" ? "following" : "",
      item.scripts ? "scripts allowed" : "scripts off",
    ]
      .filter(Boolean)
      .join(" · "),
  );
  byId("client-status").textContent = info.ready
    ? [connection, description, ...active].join(" ")
    : "This engine needs the MCP package. Install an engine with MCP support before connecting.";
  byId("client-path").textContent = info.path;
  byId("client-add").hidden = !info.editable || !info.ready || info.entry === "managed" || info.scripts;
  byId("client-remove").hidden = !info.editable || info.entry === "missing";
  byId("client-policy").hidden =
    !info.ready || !info.editable || info.method !== "file" || info.entry === "missing";
  byId("client-policy").querySelector('[data-client="ai-scripts"]').hidden = info.scripts;
  byId("client-policy").querySelector('[data-client="ai-add"]').hidden = !info.scripts;
  byId("client-bundle").hidden = !info.ready || client !== "claude-desktop";
  byId("client-link").hidden = !info.ready || info.entry === "managed" || !["cursor", "vscode"].includes(client);
  byId("client-restart").textContent =
    info.restart +
    (client === "claude-desktop" ? " Choose the extension or the settings file to avoid duplicate entries." : "") +
    (["vscode", "copilot-cli"].includes(client) ? " The file entry is shared with VS Code and Copilot CLI." : "");
  byId("client-controls").hidden = false;
  if (info.state === "connected") clearTimeout(waiting);
}

async function clientAction(action) {
  if (busy || !state?.ready) return;
  busy = true;
  controls();
  const client = byId("client").value;
  const result = byId("client-result");
  const error = byId("client-error");
  result.textContent = "";
  error.textContent = "";
  try {
    if (action !== "ai-status") {
      byId("managed-list").replaceChildren();
      byId("managed-info").textContent = "";
      if (action === "ai-remove") clearTimeout(waiting);
      const response = await api.run(action, client);
      if (!response.ok) {
        error.textContent = response.message;
      } else {
        result.textContent = response.value;
        if (
          ["ai-add", "ai-scripts", "ai-link", "ai-bundle"].includes(action) &&
          !response.value.startsWith("Cancelled")
        ) {
          clearTimeout(waiting);
          waiting = setTimeout(() => {
            result.textContent =
              "Still waiting? Restart the client, open its MCP settings and check that CAD appears once. Start a new conversation and check again.";
          }, 60000);
        }
      }
    }
    const reply = await api.run("ai-status", client);
    if (reply.ok) renderClient(reply.value);
    else {
      byId("client-controls").hidden = true;
      byId("client-status").textContent = reply.message;
    }
    if (error.textContent || result.textContent)
      (error.textContent ? error : result).scrollIntoView({ block: "nearest" });
  } catch {
    error.textContent = "Could not read the client settings. Check the CAD engine and try again.";
  } finally {
    busy = false;
    controls();
  }
}
function clientChanged() {
  clearTimeout(waiting);
  byId("client-status").textContent = "Checking local settings…";
  byId("client-controls").hidden = true;
  byId("client-policy").open = false;
  void clientAction("ai-status");
}
byId("clients").ontoggle = () => {
  if (byId("clients").open) clientChanged();
  else clearTimeout(waiting);
};
byId("client").onchange = clientChanged;
for (const button of document.querySelectorAll("[data-client]")) {
  button.onclick = () => void clientAction(button.dataset.client);
}

byId("find-managed").onclick = async () => {
  if (busy) return;
  busy = true;
  controls();
  const list = byId("managed-list");
  const info = byId("managed-info");
  list.replaceChildren();
  info.textContent = "Checking client settings…";
  try {
    const result = await api.run("ai-managed");
    if (!result.ok) {
      info.textContent = result.message;
      return;
    }
    info.textContent = result.value.length
      ? "Choose a connection to review it above."
      : "No matching file entries found.";
    for (const id of result.value) {
      const option = Array.from(byId("client").options).find((row) => row.value === id);
      if (!option) continue;
      const item = document.createElement("li"),
        button = document.createElement("button");
      button.textContent = option.textContent;
      button.onclick = () => {
        byId("client").value = id;
        byId("disconnect-apps").open = false;
        clientChanged();
        byId("client").scrollIntoView({ block: "center" });
      };
      item.append(button);
      list.append(item);
    }
  } finally {
    busy = false;
    controls();
  }
};

async function older(restore, version = "") {
  if (busy) return;
  busy = true;
  controls();
  const label = byId("older-info"),
    list = byId("older-list");
  list.replaceChildren();
  label.textContent = "Verifying older engines…";
  try {
    const response = await api.run(restore ? "restore-archived" : "archive-engine", version);
    if (!response.ok) {
      label.textContent = response.message;
      return;
    }
    const result = response.value;
    if (version) {
      label.textContent = result.cancelled
        ? "Cancelled. No changes were made."
        : (restore ? "Restored " : "Archived ") + result.moved + ". The active version is unchanged.";
      return;
    }
    label.textContent =
      "Current " +
      result.current +
      " · Rollback " +
      result.previous +
      ". " +
      (result.items.length ? "Select an installation to review." : "No eligible versions.") +
      (result.skipped ? " Protected or changed installations left alone: " + result.skipped + "." : "");
    for (const item of result.items) {
      const row = document.createElement("li"),
        button = document.createElement("button");
      button.textContent =
        (restore ? "Review restore of " : "Review archive of ") +
        item.version +
        " · " +
        Math.ceil(item.bytes / 2 ** 20) +
        " MiB";
      button.onclick = () => void older(restore, item.version);
      row.append(button);
      list.append(row);
    }
  } finally {
    busy = false;
    controls();
  }
}
byId("review-older").onclick = () => void older(false);
byId("review-archived").onclick = () => void older(true);
byId("new").onclick = () => creation(true);
byId("cancel").onclick = () => creation(false);
byId("new-project").onsubmit = (event) => {
  event.preventDefault();
  void run("create", byId("name").value);
};
byId("checksum").oninput = () => {
  bundled = false;
  byId("interpreter").hidden = state?.managed;
  byId("requirements").hidden = true;
  controls();
};
for (const button of document.querySelectorAll("[data-action]")) {
  button.onclick = () =>
    run(
      button.dataset.action,
      ["inspect", "install", "repair"].includes(button.id) ? byId("checksum").value.trim() : "",
    );
}
api.listen((kind, text) => {
  if (kind === "progress") {
    notice(text);
    const progress = byId("engine").querySelector("progress");
    progress.hidden = false;
    const percent = /(\d+)%$/.exec(text);
    if (percent) progress.value = Number(percent[1]) / 100;
    else progress.removeAttribute("value");
  } else if (!busy) void refresh(kind);
});
controls();
void refresh();

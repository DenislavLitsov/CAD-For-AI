"use strict";
const api = window.cadforaiDesktop;
const byId = (id) => document.getElementById(id);
let state;
let busy = false;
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
  for (const button of document.querySelectorAll("button")) {
    button.disabled =
      busy ||
      (button.hasAttribute("data-engine") && !state?.ready) ||
      (["inspect", "repair"].includes(button.id) && !valid) ||
      (button.id === "install" && !(valid && (state?.managed || state?.python))) ||
      (["sample", "new"].includes(button.id) && !state?.create) ||
      (!!state?.override && ["choose-engine", "rollback", "install", "repair"].includes(button.dataset.action)) ||
      button.classList.contains("missing");
  }
}

function showRequirements(result) {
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
  byId("release").textContent = state.release;
  byId("connection").textContent = state.connection;
  byId("kit").textContent = state.kit || "Select the folder containing cadforai-install.json";
  byId("interpreter").hidden = state.managed;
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
    byId("warning").textContent = "The desktop service could not complete this action. Reopen Projects and try again.";
  } finally {
    busy = false;
    progress.hidden = true;
    controls();
  }
}

byId("manage").onclick = () => panel(byId("engine").hidden);
byId("new").onclick = () => creation(true);
byId("cancel").onclick = () => creation(false);
byId("new-project").onsubmit = (event) => {
  event.preventDefault();
  void run("create", byId("name").value);
};
byId("checksum").oninput = () => {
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

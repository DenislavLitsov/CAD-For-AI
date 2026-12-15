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
  const valid = state?.kit && (state?.managed || state?.python) && /^[a-f0-9]{64}$/i.test(byId("checksum").value);
  for (const button of document.querySelectorAll("button")) {
    button.disabled =
      busy ||
      (button.hasAttribute("data-engine") && !state?.ready) ||
      (button.id === "install" && !valid) ||
      (["sample", "new"].includes(button.id) && !state?.create) ||
      (!!state?.override && ["choose-engine", "rollback", "install"].includes(button.dataset.action)) ||
      button.classList.contains("missing");
  }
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
  if (!state.ready || request === "engine") panel(true);
  if (request === "new") creation(true);
}

async function run(action, value = "") {
  if (busy) return;
  busy = true;
  controls();
  byId("warning").textContent = "";
  notice("");
  const progress = byId("engine").querySelector("progress");
  try {
    const response = await api.run(action, value);
    if (!response.ok) byId("warning").textContent = response.message;
    else {
      notice(response.value || "");
      if (action === "choose-kit") byId("checksum").value = "";
      if (action === "create") {
        creation(false);
        byId("name").value = "";
      }
    }
    await refresh();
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
byId("checksum").oninput = controls;
for (const button of document.querySelectorAll("[data-action]")) {
  button.onclick = () => run(button.dataset.action, button.id === "install" ? byId("checksum").value : "");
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

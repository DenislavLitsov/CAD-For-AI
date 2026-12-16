// DOM, formatting and feedback helpers shared by every screen.

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const SVG_NS = "http://www.w3.org/2000/svg";

// h("div.cls#id", {attrs}, children...) -> Element. Text children are escaped (never innerHTML).
export function h(tag, attrs, ...children) {
  const m = /^([a-z0-9-]+)?((?:[.#][\w-]+)*)$/i.exec(tag);
  const el = document.createElement(m[1] || "div");
  for (const part of (m[2] || "").match(/[.#][\w-]+/g) || []) {
    if (part[0] === ".") el.classList.add(part.slice(1));
    else el.id = part.slice(1);
  }
  if (attrs && (typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs))) {
    children.unshift(attrs);
    attrs = null;
  }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className += (el.className ? " " : "") + v;
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(el.dataset, v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  append(el, children);
  return el;
}

function append(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.appendChild(c instanceof Node ? c : document.createTextNode(String(c)));
  }
}

// Append children, skipping null / undefined / false (Element.append would print "null").
export function put(el, ...children) {
  append(el, children);
  return el;
}

export function clear(el, ...children) {
  el.replaceChildren();
  append(el, children);
  return el;
}

// Lucide icon by kebab name, as an SVG element (lucide 1.89.0, ISC, loaded from the CDN by index.html).
const pascal = (name) => name.replace(/(^|-)([a-z0-9])/g, (_, __, c) => c.toUpperCase());
export function icon(name, cls) {
  const L = window.lucide;
  const node = L && ((L.icons && L.icons[pascal(name)]) || L[pascal(name)]);
  if (!node) {
    const s = document.createElementNS(SVG_NS, "svg");
    s.setAttribute("class", "lucide");
    s.setAttribute("viewBox", "0 0 24 24");
    return s;
  }
  const el = L.createElement(node, { class: "lucide lucide-" + name + (cls ? " " + cls : ""), "aria-hidden": "true" });
  return el;
}

export function hydrateIcons(root = document) {
  for (const i of $$("i[data-lucide]", root)) i.replaceWith(icon(i.getAttribute("data-lucide")));
}

// The app mark: an isometric cube outline with one accent face.
export function drawMark(svg) {
  svg.replaceChildren();
  const top = document.createElementNS(SVG_NS, "path");
  top.setAttribute("d", "M12 2.6 20.2 7.3 12 12 3.8 7.3Z");
  top.setAttribute("class", "m-top");
  const outline = document.createElementNS(SVG_NS, "path");
  outline.setAttribute("d", "M12 2.6 20.2 7.3V16.7L12 21.4 3.8 16.7V7.3Z M3.8 7.3 12 12 20.2 7.3 M12 12V21.4");
  outline.setAttribute("class", "m-line");
  svg.append(top, outline);
}

// --- numbers -------------------------------------------------------------------------------------------------
export const SUP2 = "\u00b2";
export const SUP3 = "\u00b3";
export const TIMES = "\u00d7";
export const ARROW = "\u2192";
export const DOT = "\u00b7";
export const DEG = "\u00b0";
export const DIAM = "\u00d8";

export function n(v, nd = 2) {
  if (v === null || v === undefined || Number.isNaN(v)) return "-";
  const x = Math.abs(v) < 0.5 * 10 ** -nd ? 0 : v;
  return x.toLocaleString("en-US", { minimumFractionDigits: nd, maximumFractionDigits: nd });
}
export function mm(v, nd = 2) { return [n(v, nd), unit(" mm")]; }
export function unit(u) { return h("span.unit", u); }
export function vec(v, nd = 2, u = "") {
  if (!v) return "-";
  return h("span.vec",
    h("span", h("span.ax-x", "X "), n(v[0], nd)),
    h("span", h("span.ax-y", "Y "), n(v[1], nd)),
    h("span", h("span.ax-z", "Z "), n(v[2], nd)),
    u ? unit(u) : null);
}
export function ago(seconds) {
  if (seconds < 5) return "just now";
  if (seconds < 60) return `${Math.round(seconds)} s ago`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} h ago`;
  const d = Math.round(seconds / 86400);
  return d === 1 ? "yesterday" : `${d} days ago`;
}
export function middleTruncate(s, max = 34) {
  if (s.length <= max) return s;
  const keep = max - 1;
  return s.slice(0, Math.ceil(keep / 2)) + "\u2026" + s.slice(s.length - Math.floor(keep / 2));
}

// --- clipboard ----------------------------------------------------------------------------------------------
export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const ta = h("textarea", { style: { position: "fixed", left: "-9999px" } }, text);
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch { ok = false; }
    ta.remove();
    return ok;
  }
}

// --- tooltips: any element with data-tip (and optional data-key) ----------------------------------------------
let tipTimer = 0;
export function installTooltips() {
  const tip = $("#tip");
  const show = (el) => {
    const text = el.getAttribute("data-tip");
    if (!text) return;
    clear(tip, text, el.dataset.key ? h("span.kbd", el.dataset.key) : null);
    const r = el.getBoundingClientRect();
    tip.style.left = "0px";
    tip.style.top = "0px";
    tip.classList.add("show");
    const tw = tip.offsetWidth, th = tip.offsetHeight;
    let x = r.left + r.width / 2 - tw / 2;
    let y = r.bottom + 8;
    if (y + th > innerHeight - 8) y = r.top - th - 8;
    x = Math.max(8, Math.min(innerWidth - tw - 8, x));
    tip.style.left = `${x}px`;
    tip.style.top = `${y}px`;
  };
  document.addEventListener("pointerover", (e) => {
    const el = e.target.closest && e.target.closest("[data-tip]");
    clearTimeout(tipTimer);
    if (!el) { tip.classList.remove("show"); return; }
    tipTimer = setTimeout(() => show(el), 450);
  });
  document.addEventListener("pointerdown", () => { clearTimeout(tipTimer); tip.classList.remove("show"); });
  document.addEventListener("focusin", (e) => {
    const el = e.target.closest && e.target.closest("[data-tip]");
    if (el && el.matches(":focus-visible")) show(el);
  });
  document.addEventListener("focusout", () => tip.classList.remove("show"));
}

// --- toasts (bottom right, 6 s, at most 3) ------------------------------------------------------
export function toast({ kind = "accent", ico = "info", title, text, actions = [], ms = 6000 }) {
  const host = $("#toasts");
  while (host.children.length >= 3) host.firstElementChild.remove();
  const el = h("div.toast.glass", { role: "status" },
    h(`div.t-ico.${kind}`, icon(ico)),
    h("div.t-body",
      h("div.t-title", title),
      text ? h("div.t-text", text) : null,
      actions.length ? h("div.t-actions", actions.map((a) => h("button.btn.dense", {
        onclick: () => { a.run(); dismiss(); },
      }, a.label))) : null),
    h("button.btn.ghost.icon.dense", { "aria-label": "Dismiss", onclick: () => dismiss() }, icon("x")));
  const dismiss = () => {
    if (!el.isConnected) return;
    el.classList.add("out");
    setTimeout(() => el.remove(), 220);
  };
  host.appendChild(el);
  setTimeout(dismiss, ms);
  return el;
}

// --- popovers ---------------------------------------------------------------------------------------------------
let openPop = null;
export function popover(anchor, build, { align = "start", width } = {}) {
  closePopover();
  const el = h("div.popover.glass", { role: "dialog" });
  if (width) el.style.width = `${width}px`;
  build(el);
  document.body.appendChild(el);
  const place = () => {
    const r = anchor.getBoundingClientRect();
    if (!r.width) return closePopover();
    const w = el.offsetWidth;
    const x = align === "end" ? r.right - w : r.left;
    el.style.left = `${Math.max(8, Math.min(innerWidth - w - 8, x))}px`;
    const below = r.bottom + 6;
    el.style.maxHeight = `${innerHeight - 16}px`;
    el.style.overflowY = "auto";
    const above = r.top - el.offsetHeight - 6;
    el.style.top = `${below + el.offsetHeight <= innerHeight - 8 ? below : Math.max(8, above)}px`;
  };
  anchor.setAttribute("aria-expanded", "true");
  const away = (e) => {
    if (!el.contains(e.target) && !anchor.contains(e.target)) closePopover();
  };
  openPop = { el, anchor, away, place };
  document.addEventListener("pointerdown", away, { capture: true });
  window.addEventListener("resize", place);
  place();
  return el;
}
export function closePopover() {
  if (!openPop) return false;
  openPop.el.remove();
  openPop.anchor.setAttribute("aria-expanded", "false");
  document.removeEventListener("pointerdown", openPop.away, { capture: true });
  window.removeEventListener("resize", openPop.place);
  openPop = null;
  return true;
}

// --- sheets ------------------------------------------------------------------------------------------------------
export function sheet(build, cls = "") {
  const scrim = h("div.scrim");
  const box = h(`div.sheet.glass${cls ? "." + cls : ""}`, { role: "dialog", "aria-modal": "true" });
  scrim.appendChild(box);
  const close = () => { scrim.remove(); document.removeEventListener("keydown", onKey, true); };
  const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
  document.addEventListener("keydown", onKey, true);
  scrim.addEventListener("pointerdown", (e) => { if (e.target === scrim) close(); });
  build(box, close);
  document.body.appendChild(scrim);
  const f = box.querySelector("button.primary, button");
  if (f) f.focus({ preventScroll: true });
  return close;
}

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

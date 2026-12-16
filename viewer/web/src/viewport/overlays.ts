import { Vector3, type Camera } from "three";
import { kept, type Clip } from "./clipping.ts";
import type { Vec } from "../api/client.ts";
import { pinLayout, type Pin } from "./layout.ts";
import "./overlays.css";

function badge(parent: HTMLElement, name: string) {
  const element = document.createElement("span");
  element.className = "viewport-label " + name;
  element.hidden = true;
  element.setAttribute("aria-hidden", "true");
  parent.append(element);
  return element;
}

export class Labels {
  private hint: HTMLSpanElement;
  private measurement: HTMLSpanElement;
  private anchor?: Vector3;
  private wrap: HTMLElement;
  private cursor = [0, 0];
  private pinsRoot = document.createElement("div");
  private recovery = document.createElement("div");
  private timeout?: number;
  private pins = new Map<string, { pin: Pin; stem: HTMLSpanElement; button: HTMLButtonElement }>();
  onPin: (pin: Pin) => void = () => {};

  constructor(wrap: HTMLElement) {
    this.wrap = wrap;
    this.pinsRoot.className = "viewport-pins";
    wrap.querySelector("canvas")!.after(this.pinsRoot);
    this.hint = badge(wrap, "viewport-hint");
    this.measurement = badge(wrap, "viewport-distance");
    this.recovery.className = "viewport-label viewport-recovery";
    this.recovery.setAttribute("role", "status");
    this.recovery.hidden = true;
    wrap.append(this.recovery);
  }
  context(lost: boolean) {
    window.clearTimeout(this.timeout);
    this.recovery.hidden = !lost;
    if (!lost) return;
    this.hint.hidden = this.measurement.hidden = this.pinsRoot.hidden = true;
    this.recovery.textContent = "Restoring the 3D view…";
    this.timeout = window.setTimeout(() => {
      this.recovery.textContent =
        "The 3D view is still unavailable. Save any note drafts before reopening this window.";
    }, 10000);
  }
  pointer(e: PointerEvent) {
    const r = this.wrap.getBoundingClientRect();
    this.cursor = [e.clientX - r.left, e.clientY - r.top];
  }
  hover(name?: string) {
    this.hint.hidden = !name;
    if (!name) return;
    this.hint.textContent = name;
    const [x, y] = this.cursor;
    const w = this.hint.offsetWidth,
      h = this.hint.offsetHeight;
    this.hint.style.left = Math.max(4, x + 16 + w > this.wrap.clientWidth ? x - w - 16 : x + 16) + "px";
    this.hint.style.top = Math.max(4, y + 16 + h > this.wrap.clientHeight ? y - h - 16 : y + 16) + "px";
  }
  setPins(rows: Pin[]) {
    const active = new Set(rows.map((pin) => pin.id));
    for (const [id, entry] of this.pins)
      if (!active.has(id)) {
        entry.stem.remove();
        this.pins.delete(id);
      }
    for (const pin of rows) {
      let entry = this.pins.get(pin.id);
      if (!entry) {
        const stem = document.createElement("span"),
          button = document.createElement("button");
        button.type = "button";
        stem.append(button);
        this.pinsRoot.append(stem);
        entry = { pin, stem, button };
        this.pins.set(pin.id, entry);
        button.addEventListener("click", () => this.onPin(entry!.pin));
      }
      entry.pin = pin;
      const { stem, button } = entry;
      stem.className = "viewport-pin " + pin.kind;
      stem.classList.toggle("danger", /^(?:fail|error|critical)$/i.test(pin.severity ?? ""));
      button.textContent = pin.label;
      button.title =
        pin.kind === "peak"
          ? "Centre field peak · " + pin.title
          : (pin.kind === "finding" ? "Finding " : "Note ") +
            pin.label +
            (pin.title ? " · " + pin.title : "");
      button.setAttribute("aria-label", button.title);
    }
  }
  mark(points: Vec[], display = points) {
    this.anchor = undefined;
    this.measurement.hidden = true;
    if (points.length !== 2 || display.length !== 2) return;
    const p = new Vector3(...points[0]),
      q = new Vector3(...points[1]);
    const distance = p.distanceTo(q);
    this.measurement.textContent =
      (distance > 0 && distance < 0.0001
        ? distance.toPrecision(4)
        : distance.toLocaleString("en-US", { maximumFractionDigits: 4 })) + " mm";
    this.anchor = p.fromArray(display[0]).lerp(q.fromArray(display[1]), 0.5);
  }
  update(camera: Camera, visible: boolean, position: (pin: Pin) => Vector3 | undefined, clip?: Clip) {
    if (!this.anchor && !this.pins.size) return;
    const w = this.wrap.clientWidth,
      h = this.wrap.clientHeight;
    this.pinsRoot.hidden = !visible;
    if (visible && this.pins.size) {
      const layout = pinLayout(w, h);
      for (const { pin, stem, button } of this.pins.values()) {
        const at = position(pin);
        if (!at || !kept(clip, at)) {
          stem.hidden = true;
          continue;
        }
        at.project(camera);
        const x = ((at.x + 1) * w) / 2,
          y = ((1 - at.y) * h) / 2;
        const slots =
          Math.max(Math.abs(at.x), Math.abs(at.y), Math.abs(at.z)) <= 1 ? layout(x, y) : undefined;
        stem.hidden = !slots;
        if (!slots) continue;
        const dx = slots[0] - x,
          dy = slots[1] - y;
        stem.style.transform = "translate(" + x + "px," + y + "px)";
        stem.style.setProperty("--length", Math.hypot(dx, dy) + "px");
        stem.style.setProperty("--angle", Math.atan2(dy, dx) + "rad");
        button.style.transform = "translate(" + dx + "px," + dy + "px)";
      }
    }
    if (!this.anchor) return;
    const pos = this.anchor.clone().project(camera);
    this.measurement.hidden =
      !visible ||
      !kept(clip, this.anchor) ||
      Math.abs(pos.z) > 1 ||
      Math.abs(pos.x) > 1 ||
      Math.abs(pos.y) > 1;
    if (this.measurement.hidden) return;
    const radius = this.measurement.offsetWidth / 2 + 6;
    this.measurement.style.left = Math.max(radius, Math.min(w - radius, ((pos.x + 1) * w) / 2)) + "px";
    this.measurement.style.top = Math.max(10, Math.min(h - 40, ((1 - pos.y) * h) / 2 - 36)) + "px";
  }
  dispose() {
    window.clearTimeout(this.timeout);
    this.recovery.remove();
    this.pinsRoot.remove();
    this.pins.clear();
    this.measurement.remove();
    this.hint.remove();
  }
}

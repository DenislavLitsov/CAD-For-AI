import { useEffect, useRef, useState } from "react";
import { Keyboard, X } from "lucide-react";
import { cubeDirection, FACES } from "../../prototype/js/viewcube.js";
import type { MousePreset, Vec } from "./api/client";
import "./KeyboardHelp.css";

type Props = {
  mouse: MousePreset;
  changeMouse: (mouse: MousePreset) => void;
  enabled: boolean;
  available: boolean;
  view: (direction: string | Vec) => void;
};

// Use the pointer control's actual face axes. Adjacent faces share edges and corners.
const orientations = new Map<string, { direction: string | Vec; group: number }>();
for (const face of FACES) {
  for (const row of [0, -1, 1]) {
    for (const col of [0, -1, 1]) {
      const direction = cubeDirection(face, col, row) as Vec;
      const [x, y, z] = direction;
      const words = [
        z && (z > 0 ? "top" : "bottom"),
        y && (y > 0 ? "back" : "front"),
        x && (x > 0 ? "right" : "left"),
      ].filter(Boolean);
      const label = words.join(" ").replace(/^./, (c) => c.toUpperCase());
      orientations.set(label, { direction: words.length === 1 ? face.id : direction, group: words.length });
    }
  }
}

function moveOnCube(event: KeyboardEvent, button: HTMLButtonElement) {
  const cells = Array.from(button.parentElement!.querySelectorAll<HTMLButtonElement>(".vc-cell"));
  const index = cells.indexOf(button);
  const { key } = event;
  if (!key.startsWith("Arrow") || cells.length !== 9 || index < 0) return;
  event.preventDefault();
  const dx = Number(key === "ArrowRight") - Number(key === "ArrowLeft");
  const dy = Number(key === "ArrowDown") - Number(key === "ArrowUp");
  const column = (index % 3) + dx;
  if (column >= 0 && column < 3) cells[index + dx + 3 * dy]?.focus({ preventScroll: true });
}

const tools = [
  ["M", "Measure"],
  ["S", "Section"],
  ["P", "Pin a note in a shared project"],
  ["X", "X-ray"],
  ["E", "Edges"],
  ["G", "Grid"],
  ["F", "Fit model"],
  [".", "Fit selection"],
  ["Z", "Toggle focus mode"],
  ["V", "Saved views in this project"],
  ["5", "Switch projection"],
  ["?", "Open this guide"],
];

export function KeyboardHelp({ enabled, available, view, mouse, changeMouse }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const select = useRef<HTMLSelectElement>(null);
  const [licenses, setLicenses] = useState("");
  const [unavailable, setUnavailable] = useState(false);
  async function showLicenses() {
    if (licenses) return;
    setUnavailable(false);
    try {
      const response = await fetch("/assets/licenses.txt", { credentials: "omit" });
      if (!response.ok) throw Error();
      const text = await response.text();
      if (!text.trim()) throw Error();
      setLicenses(text);
    } catch {
      setUnavailable(true);
    }
  }
  useEffect(() => {
    const handle = (event: KeyboardEvent) => {
      if (
        event.defaultPrevented ||
        event.ctrlKey ||
        event.metaKey ||
        event.altKey ||
        event.isComposing ||
        document.querySelector("dialog[open]")
      )
        return;
      const target = event.target;
      if (target instanceof HTMLButtonElement && target.matches(".orientation .vc-cell"))
        moveOnCube(event, target);
      if (!enabled || event.key !== "?" || event.repeat) return;
      if (target instanceof HTMLElement && (target.isContentEditable || target.closest("input,textarea,select")))
        return;
      event.preventDefault();
      dialog.current?.showModal();
    };
    document.addEventListener("keydown", handle);
    return () => document.removeEventListener("keydown", handle);
  }, [enabled]);

  const fit = () => {
    const choice = orientations.get(select.current?.value ?? "");
    if (!available || !choice) return;
    dialog.current?.close();
    view(choice.direction);
  };
  return (
    <>
      <button
        className="keyboard-trigger"
        aria-label="Keyboard shortcuts"
        aria-haspopup="dialog"
        title={enabled ? "Keyboard shortcuts (?)" : "Keyboard shortcuts"}
        onClick={() => dialog.current?.showModal()}
      >
        <Keyboard aria-hidden="true" />
        <span>Shortcuts</span>
      </button>
      <dialog className="connect-dialog keyboard-help" ref={dialog} aria-labelledby="shortcuts-title">
        <div className="panel-title">
          <h2 id="shortcuts-title">Keyboard shortcuts</h2>
          <button type="button" aria-label="Close keyboard shortcuts" onClick={() => dialog.current?.close()}>
            <X />
          </button>
        </div>
        <div className="keyboard-body">
          <h3>View cube</h3>
          <p>
            Tab to a visible face. Use the arrow keys to reach an edge or corner, then press Enter to fit the
            model.
          </p>
          <div className="keyboard-view">
            <select ref={select} aria-label="Model orientation" disabled={!available}>
              {["Faces", "Edges", "Corners"].map((group, i) => (
                <optgroup key={group} label={group}>
                  {[...orientations]
                    .filter(([, item]) => item.group === i + 1)
                    .map(([label]) => (
                      <option key={label}>{label}</option>
                    ))}
                </optgroup>
              ))}
            </select>
            <button type="button" disabled={!available} onClick={fit}>
              Fit view
            </button>
          </div>
          {!available && <p>Open a model to choose a view.</p>}
          <h3>Mouse controls</h3>
          <select
            className="mouse-preset"
            aria-label="Mouse controls"
            value={mouse}
            onChange={(e) => changeMouse(e.target.value as MousePreset)}
          >
            <option value="orbit">Left orbit · Right pan</option>
            <option value="pan">Left pan · Right orbit</option>
            <option value="middle">Middle orbit · Right pan</option>
          </select>
          <p>
            Click to select. Scroll to zoom.{" "}
            {mouse === "middle" ? "Shift + middle drag pans." : "Hold Shift to switch the left-drag action."}
          </p>
          <h3>With the 3D model focused</h3>
          <dl>
            <dt>
              <kbd>Arrows</kbd>
            </dt>
            <dd>Orbit 15°</dd>
            <dt>
              <kbd>Shift</kbd> + <kbd>Arrows</kbd>
            </dt>
            <dd>Orbit 90°</dd>
            <dt>
              <kbd>Alt</kbd> + <kbd>Arrows</kbd>
            </dt>
            <dd>Orbit 5°</dd>
            {enabled && (
              <>
                <dt>
                  <kbd>0</kbd> <kbd>1</kbd> <kbd>3</kbd> <kbd>7</kbd>
                </dt>
                <dd>Home, front, right, top</dd>
              </>
            )}
          </dl>
          <h3>Viewer tools</h3>
          <dl>
            <dt>
              <kbd>Ctrl</kbd> + <kbd>K</kbd>
            </dt>
            <dd>Command palette</dd>
            <dt>
              <kbd>Esc</kbd>
            </dt>
            <dd>Close a dialog or clear selection</dd>
            {enabled &&
              tools.map(([key, description]) => (
                <div key={key}>
                  <dt>
                    <kbd>{key}</kbd>
                  </dt>
                  <dd>{description}</dd>
                </div>
              ))}
          </dl>
          {!enabled && <p>Single-key shortcuts are off. Enable them in Projects.</p>}
          <details
            className="viewer-licenses"
            onToggle={(event) => {
              if (event.currentTarget.open) void showLicenses();
            }}
          >
            <summary>Third-party notices</summary>
            {licenses ? (
              <pre tabIndex={0} role="region" aria-label="Bundled viewer licenses">
                {licenses}
              </pre>
            ) : (
              <p role="status">
                {unavailable ? "Notices are unavailable. Reopen this section to try again." : "Reading local notices…"}
              </p>
            )}
          </details>
        </div>
      </dialog>
    </>
  );
}

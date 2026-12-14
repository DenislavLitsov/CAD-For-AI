// Human-readable labels alongside stable face names.

import { DIAM, SUP2, n } from "./util.js";

// Split at a separator at bracket depth 0: "a^round.blend[b^c]" -> ["a", "round.blend[b^c]"].
export function splitTop(name, sep = "^") {
  const out = [];
  let depth = 0, cur = "";
  for (const ch of name) {
    if (ch === "[") depth++;
    if (ch === "]") depth--;
    if (ch === sep && depth === 0) { out.push(cur); cur = ""; } else cur += ch;
  }
  out.push(cur);
  return out;
}

// "plate.side[e]~2" -> {feature: "plate", role: "side", key: "e", split: 2}
export function parseName(name) {
  const dot = name.indexOf(".");
  if (dot < 0) return { feature: name, role: "", key: null, split: null };
  const feature = name.slice(0, dot);
  let rest = name.slice(dot + 1);
  let split = null;
  const tilde = /~(\d+)$/.exec(rest);
  if (tilde) { split = Number(tilde[1]); rest = rest.slice(0, tilde.index); }
  const b = rest.indexOf("[");
  if (b < 0) return { feature, role: rest, key: null, split };
  return { feature, role: rest.slice(0, b), key: rest.slice(b + 1, -1), split };
}

const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
const FEATURE_WORDS = { chamfer_block: "Block", prism: "Prism", tube: "Tube", import: "Imported" };
const featureWord = (f) => FEATURE_WORDS[f] || cap(f.replace(/\d+$/, "").replace(/_/g, " "));

export function faceLabel(name, props) {
  const p = parseName(name);
  const F = featureWord(p.feature);
  const num = p.key !== null && /^\d+$/.test(p.key) ? Number(p.key) + 1 : null;
  let s;
  if (p.role === "blend" || p.role === "bevel") {
    const word = p.role === "blend" ? "Fillet" : "Chamfer";
    if (!p.key) s = word;
    else {
      const [a, b] = splitTop(p.key);
      const la = faceLabel(a), lb = b ? faceLabel(b) : "";
      const fa = parseName(a).feature, fb = b ? parseName(b).feature : "";
      const strip = (l, f) => (fa === fb ? l.replace(new RegExp("^" + featureWord(f) + " "), "") : l);
      s = `${word} on ${strip(la, fa)}${b ? " / " + strip(lb, fb) : ""}`;
    }
  } else if (p.role === "wall") {
    s = num ? `${F} ${num} wall` : `${F} wall`;
  } else if (p.role === "side") {
    if (num) s = `${F} side ${num}`;
    else if (p.key) s = `${F} side ${p.key.toUpperCase()}`;
    else s = `${F} side`;
  } else if (p.role === "end" || p.role === "start") {
    // An extrusion's end faces: "top"/"bottom" when the face normal is +-z (also the default without props, as the
    // fixtures extrude along +z), else the role word itself.
    const nz = props && props.normal ? props.normal[2] : (p.role === "end" ? 1 : -1);
    const word = Math.abs(nz) > 0.9 ? (nz > 0 ? "top" : "bottom") : p.role;
    s = `${F} ${word}`;
  } else if (/^f\d+$/.test(p.role)) {
    s = `Face ${p.role.slice(1)}`;
  } else if (p.role === "face" && p.split !== null) {
    s = `Face ${p.split + 1}`;
  } else {
    s = `${F} ${p.role}${num ? " " + num : ""}`;
  }
  if (p.split !== null && p.role !== "face") s += ` (part ${p.split + 1})`;
  return s;
}

export function edgeLabel(name) {
  const [a, b] = splitTop(name);
  const la = faceLabel(a), lb = b ? faceLabel(b) : "";
  return `Edge ${la}${b ? " / " + lb : ""}`;
}

export const TYPE_WORD = {
  plane: "plane", cyl: "cylinder", cone: "cone", sphere: "sphere", torus: "torus", bspline: "free-form",
  other: "mesh region",
};
export const TYPE_ICON = {
  plane: "square", cyl: "cylinder", cone: "cone", sphere: "circle", torus: "torus", bspline: "spline", other: "shapes",
};

// The short size phrase used in hover labels and the status bar.
export function sizePhrase(f) {
  if (!f) return "";
  if (f.type === "cyl" && f.radius_mm) {
    const isHole = /hole|inner/.test(f.name);
    return isHole ? `${DIAM} ${n(2 * f.radius_mm)} mm` : `r ${n(f.radius_mm)} mm`;
  }
  if (f.type === "torus" && f.radius_mm) return `r ${n(f.radius_mm)} mm`;
  if (f.type === "cone") return `${n(f.area_mm2)} mm${SUP2}`;
  return `${n(f.area_mm2)} mm${SUP2}`;
}

// Prompt chips by selection kind.
export function promptChips(sel, model) {
  if (!sel.length) {
    return ["Check this part for 3D printing", "Where is this part weakest?", "Make it 10 % lighter"];
  }
  if (sel.length === 2) {
    return ["Make the gap between these 0.3 mm", "Make these two faces parallel", "How far apart are these?"];
  }
  const s = sel[0];
  if (s.kind === "finding") return [`Fix finding ${s.letter}`, `Explain finding ${s.letter}`, "Re-run the check"];
  if (s.kind === "edge") return ["Round this edge with a 2 mm fillet", "Chamfer this edge 1 mm", "How long is this edge?"];
  const f = model && model.faces.get(s.ref);
  if (f && f.type === "cyl" && /hole|inner/.test(f.name)) {
    const d = 2 * f.radius_mm;
    const m = Math.floor(d);
    return [
      "Make this hole 0.2 mm bigger",
      `Will an M${m} ${m <= 6 ? "screw" : "bolt"} fit this hole?`,
      "Turn this into a countersunk hole",
    ];
  }
  if (f && (f.type === "torus" || /blend/.test(f.name))) {
    return ["Make this fillet 1 mm", "Remove this fillet", "Is this fillet strong enough?"];
  }
  if (f && f.type === "plane") {
    return ["Move this face 1 mm outward", "Is the wall behind this face thick enough to print?", "Put this face on the print bed"];
  }
  return ["Make this face smoother", "What is this face?", "Check this area for 3D printing"];
}

export const PROMPT_SUFFIX = " (selected in the CAD_For_AI viewer)";

// Changed faces between two sidecars, compared by name. A modified face is
// "trimmed" when its surface stayed (same plane, or same cylinder axis and radius) and only its boundary moved, else
// "changed"; the viewer paints trimmed faces lightly so the real change stands out.
export function diffModels(base, target) {
  const added = [], removed = [], modified = [], unchanged = [];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  for (const [name, f] of target.faces) {
    const b = base.faces.get(name);
    if (!b) { added.push(name); continue; }
    const dA = Math.abs(f.area_mm2 - b.area_mm2) / Math.max(b.area_mm2, 1e-9);
    const dC = Math.hypot(...sub(f.centroid_mm, b.centroid_mm));
    const dN = f.normal && b.normal ? Math.hypot(...sub(f.normal, b.normal)) : 0;
    const dR = (f.radius_mm || 0) - (b.radius_mm || 0);
    if (dA <= 1e-3 && dC <= 1e-3 && dN <= 1e-3 && Math.abs(dR) <= 1e-4) { unchanged.push(name); continue; }
    let sameSurface = false;
    if (f.type === b.type && f.type === "plane" && f.normal && b.normal) {
      sameSurface = dN < 1e-4 && Math.abs(dot(f.normal, f.centroid_mm) - dot(b.normal, b.centroid_mm)) < 1e-3;
    } else if (f.type === b.type && (f.type === "cyl" || f.type === "cone" || f.type === "torus") && f.axis && b.axis && f.axis_point_mm && b.axis_point_mm) {
      const d = sub(f.axis_point_mm, b.axis_point_mm);
      const off = Math.hypot(...sub(d, f.axis.map((x) => x * dot(d, f.axis))));
      sameSurface = Math.abs(dR) < 1e-4 && Math.abs(Math.abs(dot(f.axis, b.axis)) - 1) < 1e-6 && off < 1e-3;
    }
    modified.push({ name, kind: sameSurface ? "trimmed" : "changed", dA: (f.area_mm2 - b.area_mm2) / b.area_mm2, dC, dR });
  }
  for (const name of base.faces.keys()) if (!target.faces.has(name)) removed.push(name);
  return { added, removed, modified, unchanged };
}

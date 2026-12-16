import * as T from "three";
import type { Vec } from "../api/client.ts";

export type FieldRow = [number, number, number, number, number, number];
export type Quantity = "stress" | "displacement";
export type FieldData = {
  result: string;
  model: string;
  hash: string;
  nodes: number;
  voxel_mm: number;
  mode: "model" | "printed";
  part: string | null;
  cols: string[];
  rows: FieldRow[];
  accuracy: { stress_rel: number; rel: number; stress_sensitivity?: number };
  warnings: string[];
  verdict: "pass" | "warn" | "fail" | "incomplete";
};

const columns = ["node", "x_mm", "y_mm", "z_mm", "von_mises_mpa", "displacement_mm"];
export const palette = ["#3448af", "#168ad2", "#119987", "#ecac34", "#d62745"];
const colors = palette.map((hex) => new T.Color(hex));
const finite = (v: unknown) => typeof v === "number" && Number.isFinite(v) && v >= 0;
export function checkField(
  data: FieldData,
  ref: string,
  hash: string,
  result: string,
  parts: readonly string[],
) {
  if (
    !data ||
    data.model !== ref ||
    data.hash !== hash ||
    data.result !== result ||
    !["model", "printed"].includes(data.mode) ||
    !["pass", "warn", "fail", "incomplete"].includes(data.verdict) ||
    (parts.length ? !data.part || !parts.includes(data.part) : data.part !== null) ||
    !Number.isSafeInteger(data.nodes) ||
    data.nodes < 1 ||
    !finite(data.voxel_mm) ||
    !data.voxel_mm ||
    !finite(data.accuracy?.stress_rel) ||
    !finite(data.accuracy?.rel) ||
    JSON.stringify(data.cols) !== JSON.stringify(columns) ||
    !Array.isArray(data.rows) ||
    data.rows.length > Math.min(data.nodes, 8192) ||
    data.rows.length < (data.nodes <= 8192 ? data.nodes : 8188) ||
    !Array.isArray(data.warnings) ||
    !data.warnings.every((w) => typeof w === "string" && /^W_[A-Z0-9_]{1,64}$/.test(w))
  )
    throw Error("The solver field does not match the displayed revision.");
  let prior = -1;
  for (const row of data.rows) {
    if (
      !Array.isArray(row) ||
      row.length !== 6 ||
      !Number.isSafeInteger(row[0]) ||
      row[0] <= prior ||
      row[0] >= data.nodes ||
      !row.every((v) => Number.isFinite(v) && Math.abs(v) <= 1e30) ||
      row[4] < 0 ||
      row[5] < 0
    )
      throw Error("Invalid solver samples. Recalculate this revision.");
    prior = row[0];
  }
  return data;
}

export function prepareField(data: FieldData, quantity: Quantity, percent: number) {
  const column = quantity === "stress" ? 4 : 5;
  // Through-model rendering draws the highest values last. The primary mesh,
  // triangle index and original order in the result are untouched.
  const sorted = [...data.rows].sort((a, b) => a[column] - b[column] || b[0] - a[0]);
  const peak = sorted[sorted.length - 1];
  const max = peak[column];
  const cutoff = max * (percent / 100);
  const selected = sorted.filter((row) => row[column] >= cutoff);
  const xyz = new Float32Array(3 * selected.length);
  const rgb = new Float32Array(xyz.length);
  const color = new T.Color();
  selected.forEach((row, i) => {
    const t = max > 0 ? (row[column] / max) * (colors.length - 1) : 0;
    const k = Math.min(colors.length - 2, Math.floor(t));
    color.lerpColors(colors[k], colors[k + 1], t - k).toArray(rgb, i * 3);
    xyz.set([row[1], row[2], row[3]], i * 3);
  });
  return {
    xyz,
    rgb,
    max,
    cutoff,
    quantity,
    peak: peak[0],
    at: peak.slice(1, 4) as Vec,
    shown: selected.length,
  };
}

export type FieldPlot = ReturnType<typeof prepareField>;

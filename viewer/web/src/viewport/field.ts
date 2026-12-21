import * as T from "three";
import type { Vec } from "../api/client.ts";

export type FieldRow = [number, number, number, number, number, number];
export type Quantity = "stress" | "displacement";
export const gridMetrics = {
  max_disp_mm: "Peak displacement",
  max_von_mises_mpa: "Peak von Mises stress",
  strain_energy_nmm: "Strain energy",
  utilisation_ratio: "Utilisation",
} as const;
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
  grid?: {
    coarse_mm: number;
    max_change_ratio: number;
    metric: keyof typeof gridMetrics;
    limit_ratio: number | null;
  } | null;
  warnings: string[];
  verdict: "pass" | "warn" | "fail" | "incomplete";
};

const columns = [
  "node",
  "x_mm",
  "y_mm",
  "z_mm",
  "von_mises_mpa",
  "displacement_mm",
];
export const palette = ["#3448af", "#168ad2", "#119987", "#ecac34", "#d62745"];
const colors = palette.map((hex) => new T.Color(hex));
const finite = (v: unknown) =>
  typeof v === "number" && Number.isFinite(v) && v >= 0;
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
    (parts.length
      ? !data.part || !parts.includes(data.part)
      : data.part !== null) ||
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
    !data.warnings.every(
      (w) => typeof w === "string" && /^W_[A-Z0-9_]{1,64}$/.test(w),
    )
  )
    throw Error("The solver field does not match the displayed revision.");
  const grid = data.grid;
  if (
    grid != null &&
    (!finite(grid.coarse_mm) ||
      grid.coarse_mm <= data.voxel_mm ||
      !finite(grid.max_change_ratio) ||
      grid.max_change_ratio > 1 ||
      typeof grid.metric !== "string" ||
      !Object.hasOwn(gridMetrics, grid.metric) ||
      (grid.limit_ratio !== null &&
        (!finite(grid.limit_ratio) || grid.limit_ratio > 1)))
  )
    throw Error("Invalid grid comparison. Recalculate this revision.");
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

export function prepareField(
  data: FieldData,
  quantity: Quantity,
  percent: number,
) {
  const column = quantity === "stress" ? 4 : 5;
  return pointPlot(
    data.rows.map((r) => [r[0], r[1], r[2], r[3], r[column]]),
    quantity,
    percent,
  );
}

export type SolidRow = [number, number, number, number, number];
export type SolidField = {
  result: string;
  model: string;
  hash: string;
  operation: string;
  size_mm: number;
  elements: number;
  nodes: number;
  fields: {
    metric: "von_mises_mpa" | "displacement_mm" | "temperature_degc" | "mode";
    count: number;
    mode_value: number | null;
    rows: SolidRow[];
  }[];
};

export function checkSolidField(
  data: SolidField,
  ref: string,
  hash: string,
  id: string,
  operation: string,
) {
  const invalid = () =>
    new Error("Invalid solver samples. Recalculate this revision.");
  if (
    !data ||
    data.model !== ref ||
    data.hash !== hash ||
    data.result !== id ||
    data.operation !== operation ||
    !Number.isSafeInteger(data.elements) ||
    data.elements < 1 ||
    !Number.isSafeInteger(data.nodes) ||
    data.nodes < 1 ||
    !finite(data.size_mm) ||
    !data.size_mm ||
    !Array.isArray(data.fields) ||
    data.fields.length < 1 ||
    data.fields.length > 24
  )
    throw invalid();
  const kinds = data.fields.map((g) => g.metric);
  if (
    operation === "fe.tet_static"
      ? kinds.join() !== "von_mises_mpa,displacement_mm"
      : operation === "fe.thermal"
        ? kinds.join() !== "temperature_degc"
        : !["fe.modal", "fe.buckling"].includes(operation) ||
          kinds.some((k) => k !== "mode")
  )
    throw invalid();
  for (const field of data.fields) {
    if (
      field.count !==
        (field.metric === "von_mises_mpa" ? 4 * data.elements : data.nodes) ||
      (field.metric === "mode" &&
        (!finite(field.mode_value) || !field.mode_value)) ||
      !Array.isArray(field.rows) ||
      !field.rows.length ||
      field.rows.length >
        Math.min(field.count, Math.floor(8192 / data.fields.length))
    )
      throw invalid();
    let previous = -1;
    for (const row of field.rows) {
      if (
        !Array.isArray(row) ||
        row.length !== 5 ||
        !Number.isSafeInteger(row[0]) ||
        row[0] <= previous ||
        row[0] >= field.count ||
        !row.every((v) => Number.isFinite(v) && Math.abs(v) <= 1e30) ||
        (field.metric !== "temperature_degc" && row[4] < 0)
      )
        throw invalid();
      previous = row[0];
    }
  }
  return data;
}

export function pointPlot(
  rows: SolidRow[],
  quantity: Quantity | "temperature" | "mode" | "integration",
  percent: number,
) {
  // Through-model rendering draws the highest values last. The primary mesh,
  // triangle index and original order in the result are untouched.
  const sorted = [...rows].sort((a, b) => a[4] - b[4] || b[0] - a[0]);
  const peak = sorted[sorted.length - 1];
  const max = peak[4];
  const min = quantity === "temperature" ? sorted[0][4] : 0;
  const cutoff = percent === 100 ? max : min + (max - min) * (percent / 100);
  const selected = sorted.filter((row) => row[4] >= cutoff);
  const xyz = new Float32Array(3 * selected.length);
  const rgb = new Float32Array(xyz.length);
  const color = new T.Color();
  selected.forEach((row, i) => {
    const t =
      max > min ? ((row[4] - min) / (max - min)) * (colors.length - 1) : 0;
    const k = Math.min(colors.length - 2, Math.floor(t));
    color.lerpColors(colors[k], colors[k + 1], t - k).toArray(rgb, i * 3);
    xyz.set([row[1], row[2], row[3]], i * 3);
  });
  return {
    xyz,
    rgb,
    max,
    min,
    cutoff,
    quantity,
    peak: peak[0],
    at: peak.slice(1, 4) as Vec,
    shown: selected.length,
  };
}

export type FieldPlot = ReturnType<typeof prepareField>;

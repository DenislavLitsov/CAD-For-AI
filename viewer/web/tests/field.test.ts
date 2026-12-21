import test from "node:test";
import assert from "node:assert/strict";
import { Plane, Points, Vector3, Color } from "three";
import {
  checkField,
  checkSolidField,
  pointPlot,
  prepareField,
  palette,
  type FieldData,
  type SolidField,
} from "../src/viewport/field.ts";
import { SurfaceMap } from "../src/viewport/surfaceMap.ts";

function fixture(): FieldData {
  return {
    model: "bar@v2",
    hash: "a".repeat(64),
    result: "r:90909090",
    nodes: 4,
    voxel_mm: 1.5,
    mode: "model",
    part: null,
    accuracy: { rel: 0.1, stress_rel: 0.5 },
    verdict: "incomplete",
    warnings: ["W_LOW_RESOLUTION"],
    cols: ["node", "x_mm", "y_mm", "z_mm", "von_mises_mpa", "displacement_mm"],
    rows: [
      [0, -3, 1, 1, 10, 0],
      [1, -1, 1, 1, 10, 0.2],
      [2, 1, 1, 1, 5, 0.4],
      [3, 3, 1, 1, 0, 1.2],
    ],
  };
}
function verified(data: FieldData, parts: string[] = []) {
  const valid = fixture();
  return checkField(data, valid.model, valid.hash, valid.result, parts);
}

test("temperature uses the actual signed range and identifies the hottest node below zero", () => {
  const field: SolidField = {
    model: "bar@v2",
    hash: "a".repeat(64),
    result: "r:01234567",
    operation: "fe.thermal",
    nodes: 3,
    elements: 1,
    size_mm: 2,
    fields: [
      {
        metric: "temperature_degc",
        count: 3,
        mode_value: null,
        rows: [
          [0, 1, 2, 3, -40],
          [1, 1, 2, 4, -20],
          [2, 1, 2, 5, -10],
        ],
      },
    ],
  };
  const verify = (r: SolidField) =>
    checkSolidField(r, field.model, field.hash, field.result, field.operation);
  assert.equal(verify(field), field);
  const plot = pointPlot(field.fields[0].rows, "temperature", 50);
  assert.deepEqual(
    [plot.min, plot.max, plot.cutoff, plot.peak, plot.shown],
    [-40, -10, -25, 2, 2],
  );
  assert.deepEqual(plot.at, [1, 2, 5]);
  assert.throws(() => verify({ ...field, model: "bar@v1" }));
  assert.throws(() => verify({ ...field, nodes: 1 }));
  assert.throws(() =>
    verify({ ...field, fields: [{ ...field.fields[0], metric: "mode" }] }),
  );
  field.fields[0].rows[2][4] = NaN;
  assert.throws(() => verify(field));
});

test("fields stay on the reviewed result and pose and reject invalid units or samples", () => {
  const ready = fixture();
  assert.equal(verified(ready), ready);
  assert.throws(() => verified(ready, ["other"]));
  assert.equal(
    verified({ ...ready, part: "rail" }, ["rail", "other"]).part,
    "rail",
  );
  for (const changes of [
    { model: "bar@v3" },
    { hash: "b".repeat(64) },
    { result: "r:11111111" },
    { nodes: 0 },
    { nodes: 5 },
    { part: "rail" },
    { mode: "unsolved" },
    { voxel_mm: -1 },
    { verdict: "verified" },
    { cols: [...ready.cols].reverse() },
    { accuracy: { stress_rel: -0.1, rel: 0.1 } },
    { warnings: ["not a code"] },
    { rows: [] },
  ]) {
    assert.throws(() => verified({ ...ready, ...changes } as FieldData));
  }
  for (const entry of [
    [1, -1, 1, 1, NaN, 0.1],
    [1, -1, 1, 1, 1, -1],
    [1, -1, 1, 1, 1],
    [0, 2, 2, 2, 5, 0],
    [1, 1e75, 0, 0, 5, 0],
  ]) {
    const changed = fixture();
    changed.rows[1] = entry as FieldData["rows"][number];
    assert.throws(() => verified(changed));
  }
});

test("grid comparison accepts legacy fields and validates coarse resolution, ratios and metric names", () => {
  const field = fixture();
  const grid = {
    coarse_mm: 3,
    max_change_ratio: 0.06,
    metric: "strain_energy_nmm",
    limit_ratio: 0.02,
  } as const;
  assert.equal(verified({ ...field, grid: null }).grid, null);
  assert.equal(verified({ ...field, grid }).grid, grid);
  for (const invalid of [
    { coarse_mm: 1.5 },
    { coarse_mm: Infinity },
    { max_change_ratio: -1 },
    { max_change_ratio: NaN },
    { limit_ratio: 1.01 },
    { metric: "toString" },
  ]) {
    assert.throws(() =>
      verified({ ...field, grid: { ...grid, ...invalid } } as FieldData),
    );
  }
});

test("a threshold keeps the actual extrema and the original node positions in both quantities", () => {
  const field = fixture();
  const original = structuredClone(field);
  const stress = prepareField(field, "stress", 100);
  assert.equal(stress.max, 10);
  assert.equal(stress.peak, 0, "ties choose the first node");
  assert.deepEqual(stress.at, [-3, 1, 1]);
  assert.equal(stress.shown, 2);
  assert.deepEqual(Array.from(stress.xyz), [-1, 1, 1, -3, 1, 1]);
  const displacement = prepareField(field, "displacement", 25);
  assert.equal(displacement.max, 1.2);
  assert.equal(displacement.peak, 3);
  assert.equal(displacement.shown, 2);
  assert.deepEqual(displacement.at, [3, 1, 1]);
  assert.deepEqual(
    Array.from(displacement.xyz),
    [1, 1, 1, 3, 1, 1],
    "values do not deform positions",
  );
  assert.deepEqual(field, original);
  assert.deepEqual(
    displacement.rgb.slice(-3),
    Float32Array.from(new Color(palette.at(-1)).toArray()),
  );
  for (const row of field.rows) row[5] = 0;
  const zero = prepareField(field, "displacement", 100);
  assert.equal(zero.shown, 4);
  assert.ok(zero.rgb.every(Number.isFinite));
  assert.deepEqual(
    zero.rgb.slice(-3),
    Float32Array.from(new Color(palette[0]).toArray()),
  );
});

test("point layers reuse buffers for depth changes, honor section cuts and release all resources", () => {
  const field = fixture(),
    layer = new SurfaceMap();
  const stress = prepareField(field, "stress", 0);
  layer.field(stress, true);
  const cloud = layer.group.children[0] as Points;
  assert.ok(cloud instanceof Points);
  assert.equal(cloud.geometry.getAttribute("position").count, 4);
  const material = cloud.material;
  assert.ok(!Array.isArray(material) && material.map);
  const releases: string[] = [];
  material.map.addEventListener("dispose", () => releases.push("sprite"));
  material.addEventListener("dispose", () => releases.push("material"));
  cloud.geometry.addEventListener("dispose", () => releases.push("geometry"));
  assert.equal(material.depthTest, false);
  const plane = new Plane(new Vector3(1, 0, 0), 0);
  layer.section(plane);
  layer.field(stress, false);
  assert.equal(layer.group.children[0], cloud);
  assert.equal(material.depthTest, true);
  assert.deepEqual(material.clippingPlanes, [plane]);
  assert.deepEqual(releases, []);
  layer.field(prepareField(field, "displacement", 100), false);
  assert.deepEqual(releases.sort(), ["geometry", "material", "sprite"]);
  layer.clear();
  layer.clear();
  assert.equal(releases.length, 3);
  assert.equal(layer.group.children.length, 0);
});

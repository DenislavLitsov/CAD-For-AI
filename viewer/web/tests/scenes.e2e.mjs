// Validate the real GLBs with an independent parser. No browser, web service or test data upload.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { dirname, join, resolve } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { validateBytes, version } from "gltf-validator";

function buildScenes() {
  const win = process.platform === "win32";
  const cli =
    process.env.CADFORAI_COMMAND || resolve("../../.venv", win ? "Scripts/cadforai.exe" : "bin/cadforai");
  const python = join(dirname(cli), win ? "python.exe" : "python");
  const source = fileURLToPath(new URL("./scene_cases.py", import.meta.url));
  const result = spawnSync(python, ["-I", "-X", "utf8", source], {
    encoding: "utf8",
    windowsHide: true,
    maxBuffer: 40 * 1024 * 1024,
    timeout: 140000,
  });
  if (result.error) throw result.error;
  assert.equal(result.status, 0, result.stderr.slice(-2048));
  return result.stdout
    .trim()
    .split(/\r?\n/)
    .map((line) => JSON.parse(line));
}

function checkRanges(bytes, index) {
  const size = bytes.readUInt32LE(12);
  const scene = JSON.parse(bytes.subarray(20, 20 + size).toString("utf8"));
  assert.equal(scene.buffers.length, 1);
  assert.equal(scene.buffers[0].uri, undefined);
  assert.equal(scene.images, undefined);
  const children = scene.nodes[0].children;
  const counts = children.map((n) => {
    const mesh = scene.meshes[scene.nodes[n].mesh];
    return mesh.primitives
      .filter((p) => p.mode === 4)
      .reduce((sum, p) => sum + scene.accessors[p.indices].count / 3, 0);
  });
  assert.equal(
    counts.reduce((sum, n) => sum + n, 0),
    index.tess.tris,
    "instance triangle count",
  );
  const table = index.faces;
  const cursors = counts.map(() => 0);
  for (const row of table.rows) {
    const prim = row[table.cols.indexOf("prim")];
    const start = row[table.cols.indexOf("start")],
      count = row[table.cols.indexOf("count")];
    assert.ok(count > 0 && prim >= 0 && prim < counts.length, "face on an unknown node");
    assert.equal(start, cursors[prim], "overlap or hole in picking ranges");
    cursors[prim] += count;
  }
  assert.deepEqual(cursors, counts, "picking must account for all triangles on every displayed part");
  return scene;
}

test(
  "Khronos validates viewer scenes and picking ranges for every displayed kind",
  { timeout: 170000 },
  async (t) => {
    const scenes = buildScenes();
    assert.equal(scenes.length, 12);
    const seen = new Set();
    t.diagnostic("Khronos glTF validator " + version());
    for (const { name, index, glb } of scenes) {
      const bytes = Buffer.from(glb, "base64");
      const result = await validateBytes(new Uint8Array(bytes), { format: "glb", maxIssues: 100 });
      const { numErrors, numWarnings, numInfos, messages, truncated } = result.issues;
      const cost = index.tess.tris ? bytes.length / index.tess.tris : null;
      t.diagnostic(
        JSON.stringify({
          name,
          kind: index.kind,
          bytes: bytes.length,
          tris: index.tess.tris,
          bytesPerTriangle: cost?.toFixed(2),
          numErrors,
          numWarnings,
          numInfos,
        }),
      );
      const problems = messages.filter((m) => m.severity < 2);
      assert.equal(numErrors + numWarnings, 0, name + ": " + JSON.stringify(problems.slice(0, 4)));
      assert.equal(truncated, false, name);
      const scene = checkRanges(bytes, index);
      if (["dense", "wide", "single"].includes(name)) {
        const mesh = scene.meshes[0].primitives.find((p) => p.mode === 4);
        const accessor = scene.accessors[mesh.indices];
        const view = scene.bufferViews[accessor.bufferView];
        assert.equal(accessor.componentType, name === "wide" ? 5125 : 5123);
        assert.equal(view.byteLength, index.tess.tris * (name === "wide" ? 12 : 6));
        assert.ok(scene.bufferViews.every((v) => v.byteOffset % 4 === 0));
      }
      if (name === "preview") assert.equal(index.tess.preview, true);
      if (name === "reduced") assert.equal(index.tess.decimated, true);
      if (name === "dense") assert.ok(index.tess.tris > 50000);
      if (index.tess.tris >= 1000)
        assert.ok(cost <= 100, name + " exceeds the representative display size limit");
      if (name === "translated") {
        const invalid = structuredClone(index);
        invalid.faces.rows[0][invalid.faces.cols.indexOf("count")]++;
        assert.throws(() => checkRanges(bytes, invalid), /overlap or hole/);
        const short = await validateBytes(new Uint8Array(bytes.subarray(0, bytes.length - 4)), {
          format: "glb",
        });
        assert.ok(short.issues.numErrors > 0, "a truncated file must fail");
      }
      seen.add(index.kind);
    }
    assert.deepEqual([...seen].sort(), ["asm", "brep", "flat", "mesh", "pointcloud", "sketch", "surface"]);
  },
);

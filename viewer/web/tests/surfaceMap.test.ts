import { test } from "node:test";
import assert from "node:assert/strict";
import { Plane, Vector3, Mesh } from "three";
import {
  SurfaceMap,
  draftBand,
  wallColor,
  tint,
  layerAreas,
  type SteepMap,
  type Triangle,
  type WallMap,
} from "../src/viewport/surfaceMap.ts";

test("draft bands use signed face ranges, including mixed curved faces and strict thresholds", () => {
  assert.equal(draftBand(1, 90, 1), 0);
  assert.equal(draftBand(-90, -1, 1), 1);
  assert.equal(draftBand(-0.2, 0.2, 1), 2);
  assert.equal(draftBand(0, 0, 1), 2);
  assert.equal(draftBand(-90, 90, 1), 3);
  assert.equal(draftBand(0.5, 1, 1), 3);
  assert.equal(draftBand(-1, 0, 1), 3);
});

test("colour cutoffs reflect the exact thickness limit and include a caution band", () => {
  assert.equal(wallColor(0.799, 0.8), tint.thin);
  assert.equal(wallColor(0.8, 0.8), tint.close);
  assert.equal(wallColor(1, 0.8), tint.thick);
});
test("surface overlay is clipped, can isolate refined layers, and releases geometry when cleared", () => {
  const triangles: Triangle[] = [
    [1, 0.1, 0, 0, 1, 0, 1, 2],
    [1, 0.15, 1, 2, 1, 0, 2, 2],
    [3, 0.5, 0, 0, 3, 0, 0, 4],
  ];
  assert.deepEqual(layerAreas(triangles), [
    [1, 2],
    [3, 6],
  ]);
  const map = new SurfaceMap();
  const report = { mode: "overhang", data: { triangles } } as SteepMap;
  map.show(report, true, 0);
  const object = map.group.children[0] as Mesh;
  assert.equal(object.geometry.attributes.position.count, 9);
  assert.equal(object.geometry.drawRange.count, Infinity);
  assert.equal((object.material as any).depthTest, false);
  const clip = new Plane(new Vector3(1, 0, 0), 2);
  map.section(clip);
  assert.equal((object.material as any).clippingPlanes[0], clip);
  map.show(report, false, 3);
  assert.deepEqual(object.geometry.drawRange, { start: 6, count: 3 });
  assert.equal((object.material as any).depthTest, true);
  let released = 0;
  object.geometry.addEventListener("dispose", () => released++);
  map.show(
    {
      mode: "thickness",
      options: { limit_mm: 1 },
      data: {
        points: [
          [0, 0, 0, 0.4],
          [0, 0, 1, 2],
        ],
      },
    } as WallMap,
    false,
    0,
  );
  assert.equal(released, 1);
  map.clear();
  assert.equal(map.group.children.length, 0);
});

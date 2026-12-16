import test from "node:test";
import assert from "node:assert/strict";
import { BufferAttribute, BufferGeometry, Mesh } from "three";
import { RevisionCache } from "../src/viewport/revisions.ts";
import { Picking } from "../src/viewport/picking.ts";

test("the display cache is scoped to one workspace and model, with distinct quality levels", () => {
  const cache = new RevisionCache<string>(100, 10);
  assert.equal(cache.remember("A", "fine", 20, "outside"), false);
  cache.select("first/piece");
  assert.ok(cache.remember("A", "fine", 20, "piece1"));
  assert.equal(cache.get("A", "coarse"), undefined);
  assert.equal(cache.get("B", "fine"), undefined);
  cache.select("first/piece");
  assert.equal(cache.get("A", "fine"), "piece1");
  cache.select("second/piece");
  assert.equal(cache.get("A", "fine"), undefined);
  cache.remember("A", "fine", 20, "piece2");
  cache.select("second/other");
  assert.equal(cache.get("A", "fine"), undefined);
  cache.remember("A", "fine", 20, "other");
  cache.select("");
  assert.equal(cache.get("A", "fine"), undefined);
});

test("size, count and recency bound memory even when a key is replaced", () => {
  const cache = new RevisionCache<string>(100, 10);
  cache.select("part");
  for (const n of [-1, 0, 9, 100.25, 101, Infinity, NaN]) assert.ok(!cache.remember("A", "q", n, "unused"));
  cache.remember("A", "q", 40, "a");
  cache.remember("B", "q", 40, "b");
  assert.equal(cache.get("A", "q"), "a");
  cache.remember("C", "q", 20, "c");
  assert.equal(cache.get("B", "q"), undefined);
  cache.remember("A", "q", 80, "updated");
  assert.equal(cache.get("C", "q"), "c");
  assert.equal(cache.get("A", "q"), "updated");
  cache.remember("D", "q", 95, "d");
  assert.equal(cache.get("A", "q"), undefined);
  assert.equal(cache.get("C", "q"), undefined);
  assert.equal(cache.get("D", "q"), "d");
});

test("the picking worker receives a private copy at the original index width", () => {
  for (const ArrayType of [Uint16Array, Uint32Array]) {
    const source = new ArrayType(3 * 8192);
    source.set([0, 2, 1]);
    const points = new Float32Array([0, 0, 0, 0, 1, 0, 1, 0, 0]);
    const model = new Mesh(
      new BufferGeometry()
        .setIndex(new BufferAttribute(source, 1))
        .setAttribute("position", new BufferAttribute(points, 3)),
    );
    let copy: { indices: Uint16Array | Uint32Array; positions: Float32Array } | undefined;
    const picking = new Picking(
      () =>
        ({
          terminate() {},
          postMessage(data: unknown, transfer: ArrayBuffer[]) {
            copy = structuredClone(data, { transfer }) as typeof copy;
          },
        }) as unknown as Worker,
    );
    picking.reset([model]);
    assert.ok(copy);
    assert.equal(copy.indices.constructor, ArrayType);
    assert.equal(source.length, 3 * 8192);
    assert.deepEqual(copy.indices, source);
    assert.equal(points.length, 9);
    assert.deepEqual(copy.positions, points);
    picking.reset();
  }
});

test("only completed trees for the same immutable buffers can be reused", () => {
  const workers: { terminate: () => void; postMessage: () => void; onmessage?: Function }[] = [];
  const picking = new Picking(() => {
    const worker = { terminate() {}, postMessage() {} };
    workers.push(worker);
    return worker as unknown as Worker;
  });
  const position = new BufferAttribute(new Float32Array(9), 3);
  const index = new BufferAttribute(new Uint32Array(3 * 8192), 1);
  const make = (points = position) =>
    new Mesh(new BufferGeometry().setIndex(index).setAttribute("position", points));
  const first = make();
  picking.reset([first]);
  assert.ok(picking.building);
  picking.reset([]);
  workers[0].onmessage!({ data: { leaf: 999 } });
  assert.equal(picking.tree(first), undefined);
  picking.reset([first]);
  const tree = { leaf: 16, order: new Uint32Array(), bounds: new Float32Array() };
  workers[1].onmessage!({ data: tree });
  assert.equal(picking.tree(first), tree);
  picking.reset();
  const clone = make();
  picking.reset([clone]);
  assert.equal(workers.length, 2);
  assert.equal(picking.tree(clone), tree);
  assert.equal(picking.building, false);
  const moved = make(position.clone());
  picking.reset([moved]);
  assert.ok(picking.building);
  assert.equal(picking.tree(moved), undefined);
  assert.equal(workers.length, 3);
  picking.reset();
});

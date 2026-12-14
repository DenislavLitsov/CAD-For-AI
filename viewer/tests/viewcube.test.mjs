import assert from "node:assert/strict";
import test from "node:test";
import { FACES, bindCubePointer, cubeDirection, projectFace } from "../prototype/js/viewcube.js";
import { projectedCenter } from "../prototype/js/framing.js";

test("asymmetric outlines have equal margins in both projections", () => {
  const points = [[-6, -2, 1], [4, -5, -2], [2, 1, 4], [3, 8, 2], [-3, 3, 3]];
  assert.deepEqual(projectedCenter(points, Infinity), [-1, 1.5]);
  for (const distance of [6, 12, 100, Infinity]) {
    const offset = projectedCenter(points, distance);
    assert.deepEqual(projectedCenter(new Float64Array(points.flat()), distance), offset);
    for (const axis of [0, 1]) {
      const project = (p, shift) => (p[axis] - shift) / (1 - p[2] / distance);
      const before = points.map((p) => Math.abs(project(p, 0)));
      const after = points.map((p) => project(p, offset[axis]));
      assert.ok(Math.abs(Math.max(...after) + Math.min(...after)) < 1e-8);
      assert.ok(Math.max(...after) <= Math.max(...before) + 1e-8);
    }
  }
});

test("the model centers in the remaining space when a panel covers the canvas", () => {
  const points = [[-5, -4, 3], [1, 6, 0], [4, -2, -2]];
  const desired = [2, 3];
  for (const distance of [15, Infinity]) {
    const offsets = projectedCenter(points, distance, desired);
    for (const axis of [0, 1]) {
      const screen = points.map((p) => (p[axis] - offsets[axis]) / (1 - p[2] / distance));
      const middle = (Math.min(...screen) + Math.max(...screen)) / 2;
      assert.ok(Math.abs(middle - desired[axis]) < 1e-8);
    }
  }
});

test("each straight-on view has one full-size, upright, clickable face", () => {
  for (const { id, n, r, u } of FACES) {
    const rotation = n.flatMap((v, i) => [r[i], u[i], v, 0]);
    for (const face of FACES) {
      const projection = projectFace(face, rotation);
      if (id === face.id) assert.equal(projection.join(), "1,0,0,1,0,0", id);
      else assert.equal(projection, null);
    }
  }
});

test("all 54 face regions map to the same 26 views from either side of a seam", () => {
  const regions = new Map();
  for (const face of FACES) {
    for (let row = -1; row <= 1; row++) {
      for (let column = -1; column <= 1; column++) {
        const key = cubeDirection(face, column, row).join(",");
        if (!regions.has(key)) regions.set(key, []);
        regions.get(key).push(face.id);
      }
    }
  }
  assert.equal(regions.size, 26);
  for (const x of [-1, 0, 1]) for (const y of [-1, 0, 1]) for (const z of [-1, 0, 1]) {
    if (!x && !y && !z) continue;
    const adjacent = [
      ["left", null, "right"][x + 1],
      ["front", null, "back"][y + 1],
      ["bottom", null, "top"][z + 1],
    ].filter(Boolean);
    const key = [x, y, z].join(",");
    assert.deepEqual(regions.get(key)?.sort(), adjacent.sort(), key);
  }
  const front = FACES.find((face) => face.id === "front");
  assert.deepEqual(cubeDirection(front, 1, -1), [1, -1, 1]);
  assert.deepEqual(cubeDirection(front, -1, 0), [-1, -1, 0]);
});

function pointerFixture() {
  const listeners = new Map();
  const captures = [], rotations = [];
  const root = {
    addEventListener(name, callback, capture) {
      if (name === "click") assert.equal(capture, true);
      listeners.set(name, callback);
    },
  };
  const cell = { setPointerCapture: (id) => captures.push(id) };
  bindCubePointer(root, (dx, dy) => rotations.push([dx, dy]));
  function send(name, props = {}) {
    let stopped = false;
    listeners.get(name)({
      pointerId: 7, target: cell, button: 0, isPrimary: true,
      clientX: 10, clientY: 20, detail: 1,
      stopPropagation() { stopped = true; },
      ...props,
    });
    return stopped;
  }
  return { send, captures, rotations };
}

test("a click with slight hand movement stays on the pressed cell", () => {
  const { send, captures, rotations } = pointerFixture();
  send("pointerdown");
  send("pointermove", { clientX: 11, clientY: 22 });
  send("pointerup");
  assert.deepEqual(captures, [7]);
  assert.deepEqual(rotations, []);
  assert.equal(send("click"), false);
});

test("orbiting suppresses the release click and leaves subsequent activations usable", () => {
  const { send, rotations } = pointerFixture();
  send("pointerdown");
  send("pointermove", { clientX: 12 });
  send("pointermove", { clientX: 14 });
  send("pointermove", { clientX: 15, clientY: 23 });
  send("pointerup");
  send("lostpointercapture");
  assert.deepEqual(rotations, [[4, 0], [1, 3]]);
  assert.equal(send("click"), true);
  assert.equal(send("click", { detail: 0 }), false);
  send("pointerdown");
  send("pointerup");
  assert.equal(send("click"), false);
});

test("secondary buttons, extra touches and cancelled pointers cannot orbit the model", () => {
  for (const end of ["pointercancel", "lostpointercapture"]) {
    const { send, captures, rotations } = pointerFixture();
    send("pointerdown", { button: 2 });
    send("pointerdown", { isPrimary: false });
    send("pointermove", { clientX: 100 });
    send("pointerdown");
    send("pointermove", { clientX: 100, pointerId: 8 });
    send(end);
    send("pointermove", { clientX: 100 });
    assert.deepEqual(captures, [7]);
    assert.deepEqual(rotations, []);
  }
});

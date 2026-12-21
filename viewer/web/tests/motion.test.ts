import { test } from "node:test";
import assert from "node:assert/strict";
import { Matrix4, Vector3 } from "three";
import { solvePose, triangleAt } from "../src/viewport/motion.ts";
import type { Joint } from "../src/api/client.ts";

const hinge: Joint = {
  name: "angle",
  kind: "revolute",
  parent: "base",
  child: "lid",
  origin_mm: [-20, 0, 10],
  axis: [0, -1, 0],
  range: [0, 120],
  home: 0,
  unit: "deg",
  driver: null,
  ratio: null,
  offset: null,
};
const translation = (x: number, y: number, z: number) => new Matrix4().makeTranslation(x, y, z);
const home = new Map([
  ["base", new Matrix4()],
  ["lid", translation(20, 0, 10)],
]);
const position = (m: Matrix4) =>
  new Vector3()
    .setFromMatrixPosition(m)
    .toArray()
    .map((n) => Math.round(n * 1e8) / 1e8);

test("rotate about a displaced hinge without changing the saved placements", () => {
  const { placed } = solvePose(home, [hinge], { angle: 90 });
  assert.deepEqual(position(placed.get("lid")!), [-20, 0, 50]);
  assert.deepEqual(position(home.get("lid")!), [20, 0, 10]);
  assert.deepEqual(position(placed.get("base")!), [0, 0, 0]);
});

test("a coupled rack translates in the rotated parent's frame with nonzero home", () => {
  const bodies = new Map(home).set("rack", translation(20, 0, 10));
  const joint: Joint = {
    ...hinge,
    name: "travel",
    kind: "prismatic",
    parent: "lid",
    child: "rack",
    unit: "mm",
    home: 3,
    axis: [1, 0, 0],
    range: null,
    driver: "angle",
    ratio: -0.1,
    offset: 3,
  };
  const { placed, values } = solvePose(bodies, [joint, hinge], { angle: 90 });
  assert.equal(values.travel, -6);
  assert.deepEqual(position(placed.get("rack")!), [-20, 0, 41]);
});

test("reject out-of-range values and cycles before rendering", () => {
  assert.throws(() => solvePose(home, [hinge], { angle: 121 }), /outside/);
  assert.throws(() => solvePose(home, [hinge], { angle: NaN }), /outside/);
  assert.throws(() => solvePose(home, [{ ...hinge, parent: "lid" }], {}), /hierarchy/);
  assert.throws(() => solvePose(home, [{ ...hinge, driver: "angle", ratio: 1, offset: 0 }], {}), /coupling/);
});

test("joint names do not inherit JavaScript prototype members", () => {
  const { values } = solvePose(home, [{ ...hinge, name: "constructor" }], {});
  assert.equal(values["constructor"], 0);
});

test("compound joint uses the entire saved product of rotations and translations", () => {
  const axis = (key: string, direction: [number, number, number], rest = 0): Joint => ({
    ...hinge,
    name: "pivot." + key,
    axis: direction,
    origin_mm: [0, 0, 10],
    range: null,
    home: rest,
  });
  const ball = [axis("rx", [1, 0, 0]), axis("ry", [0, 1, 0]), axis("rz", [0, 0, 1])];
  const values = { "pivot.rx": 90, "pivot.ry": 90 };
  const atRightAngle = solvePose(home, ball, values);
  assert.deepEqual(position(atRightAngle.placed.get("lid")!), [0, 20, 10]);
  const saved = ball.map((joint) => ({ ...joint, home: atRightAngle.values[joint.name] }));
  const restored = solvePose(atRightAngle.placed, saved, { "pivot.rx": 0, "pivot.ry": 0 });
  assert.deepEqual(position(restored.placed.get("lid")!), [20, 0, 10]);
  const slide = { ...axis("z", [0, 0, 1]), kind: "prismatic", unit: "mm" };
  const twist = solvePose(home, [slide, ball[2]], { "pivot.z": 6, "pivot.rz": 90 });
  assert.deepEqual(position(twist.placed.get("lid")!), [0, 20, 16]);
});

test("a hit belongs to one named face, with gaps and exclusive ends", () => {
  const ranges = [
    { name: "lower", start: 0, count: 10 },
    { name: "upper", start: 12, count: 5 },
  ];
  assert.equal(triangleAt(ranges, 9)?.name, "lower");
  assert.equal(triangleAt(ranges, 10), undefined);
  assert.equal(triangleAt(ranges, 12)?.name, "upper");
  assert.equal(triangleAt(ranges, 17), undefined);
  assert.equal(triangleAt([], 0), undefined);
});

import assert from "node:assert/strict";
import { test } from "node:test";
import { MeshStandardMaterial, ShaderLib } from "three";
import { SurfaceLighting, original } from "../src/viewport/appearance.ts";

function compile(m: MeshStandardMaterial) {
  const shader = { uniforms: {}, fragmentShader: ShaderLib.standard.fragmentShader };
  m.onBeforeCompile(shader as Parameters<typeof m.onBeforeCompile>[0], null as never);
  return shader as typeof shader & {
    uniforms: {
      cadSurface: { value: { x: number; y: number; z: number; w: number } };
      cadPickTint: { value: number };
    };
  };
}

test("no custom shading in the default view and no changes to analysis or difference colours", () => {
  const lighting = new SurfaceLighting();
  const materials = Array.from({ length: 9 }, () => new MeshStandardMaterial());
  lighting.install(materials);
  assert.ok(materials.every((m) => m.version === 0));
  assert.equal(compile(materials[0]).fragmentShader, ShaderLib.standard.fragmentShader);
  lighting.configure({ ...original, mode: "studio" });
  lighting.install(materials);
  const versions = materials.map((m) => m.version);
  assert.deepEqual(versions, [1, 1, 1, 0, 0, 0, 0, 0, 0]);
  const [base, hover, selection] = materials.slice(0, 3).map(compile);
  assert.equal(base.uniforms.cadSurface, selection.uniforms.cadSurface);
  assert.equal(base.uniforms.cadSurface, hover.uniforms.cadSurface);
  assert.equal(base.uniforms.cadPickTint.value, 0);
  assert.ok(hover.uniforms.cadPickTint.value < selection.uniforms.cadPickTint.value);
  for (const shader of [base, hover, selection]) {
    const src = shader.fragmentShader;
    assert.equal(src.split("reflect(-geometryViewDir, normal)").length, 2);
    assert.ok(src.includes("#include <clipping_planes_fragment>"));
    assert.ok(src.includes("#include <opaque_fragment>"));
    assert.ok(src.includes("#include <colorspace_fragment>"));
  }
  assert.equal(lighting.prepare(false), false);
  assert.equal(base.uniforms.cadSurface.value.x, 1);
  lighting.configure({ mode: "zebra", angle: 90, stripes: 22 });
  assert.equal(lighting.prepare(false), true);
  assert.equal(base.uniforms.cadSurface.value.x, 2);
  assert.ok(Math.abs(base.uniforms.cadSurface.value.y) < 1e-12);
  assert.equal(base.uniforms.cadSurface.value.z, 1);
  assert.equal(base.uniforms.cadSurface.value.w, 22);
  lighting.install(materials);
  assert.deepEqual(
    materials.map((m) => m.version),
    versions,
  );
  assert.equal(lighting.prepare(true), false);
  assert.equal(base.uniforms.cadSurface.value.x, 0);
  assert.equal(lighting.prepare(false), true);
  lighting.configure(original);
  assert.equal(lighting.prepare(false), false);
  assert.equal(selection.uniforms.cadSurface.value.x, 0);
});

test("angle and stripe edits reuse installed materials until CAD shading is left again", () => {
  const lighting = new SurfaceLighting();
  assert.equal(lighting.configure(original), false);
  assert.equal(lighting.configure({ ...original, mode: "studio" }), true);
  assert.equal(lighting.configure({ ...original, mode: "studio", angle: -180 }), false);
  assert.equal(lighting.configure({ ...original, mode: "zebra", stripes: 20 }), false);
  assert.equal(lighting.configure(original), false);
  assert.equal(lighting.configure({ ...original, mode: "zebra" }), true);
});

test("shared material programs use independent controls in each local view", () => {
  const a = new SurfaceLighting(),
    b = new SurfaceLighting();
  const left = new MeshStandardMaterial(),
    right = new MeshStandardMaterial();
  a.configure({ mode: "zebra", angle: -90, stripes: 4 });
  b.configure({ mode: "studio", angle: 0, stripes: 12 });
  a.attach(left);
  b.attach(right);
  const u = compile(left).uniforms.cadSurface;
  const v = compile(right).uniforms.cadSurface;
  assert.equal(left.customProgramCacheKey(), right.customProgramCacheKey());
  assert.notEqual(u, v);
  assert.ok(a.prepare(false));
  assert.equal(v.value.x, 0);
  b.prepare(false);
  assert.equal(u.value.x, 2);
  assert.equal(u.value.z, -1);
  assert.equal(v.value.x, 1);
});

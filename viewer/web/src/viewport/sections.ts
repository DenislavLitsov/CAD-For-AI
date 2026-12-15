import * as T from "three";
import { SectionBox } from "./clipping.ts";

// Draw signed front/back crossing counts into stencil. The plane shades nonzero
// winding only, so through-holes and gaps between parts stay open as the cut moves.
export class SectionCaps {
  readonly group = new T.Group();
  private back: T.MeshBasicMaterial;
  private front: T.MeshBasicMaterial;
  private cut: T.Mesh<T.PlaneGeometry, T.ShaderMaterial>;
  private plane: T.Plane;
  private copies: { source: T.Mesh; front: T.Mesh; back: T.Mesh }[] = [];

  constructor(plane: T.Plane, order = -1) {
    this.plane = plane;
    const mask = (side: T.Side, operation: T.StencilOp) =>
      new T.MeshBasicMaterial({
        colorWrite: false,
        depthTest: false,
        depthWrite: false,
        side,
        clippingPlanes: [plane],
        stencilWrite: true,
        stencilZPass: operation,
      });
    this.back = mask(T.BackSide, T.IncrementWrapStencilOp);
    this.front = mask(T.FrontSide, T.DecrementWrapStencilOp);
    this.cut = new T.Mesh(
      new T.PlaneGeometry(),
      new T.ShaderMaterial({
        side: T.DoubleSide,
        stencilWrite: true,
        stencilFunc: T.NotEqualStencilFunc,
        stencilZPass: T.ReplaceStencilOp,
        stencilZFail: T.ReplaceStencilOp,
        uniforms: { spacing: { value: 1 } },
        vertexShader: `
        varying float stripe;
        uniform float spacing;
        void main() {
          vec4 world=modelMatrix*vec4(position,1.);
          stripe=dot(world.xyz,vec3(1.,-1.,1.))/spacing;
          gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);
        }`,
        fragmentShader: `
        varying float stripe;
        void main() {
          float width=clamp(fwidth(stripe),0.015,0.5);
          float line=smoothstep(0.,width,abs(fract(stripe)-.5));
          gl_FragColor=vec4(mix(vec3(.58,.17,.055),vec3(.98,.56,.26),line),1.);
          #include <colorspace_fragment>
        }`,
      }),
    );
    this.group.renderOrder = order;
    // Each face of a section box has its own stencil pass. The finite cap
    // rectangle intentionally leaves some mask pixels unpainted outside it.
    this.cut.onAfterRender = (renderer) => renderer.clearStencil();
    this.group.visible = false;
  }

  reset(meshes: T.Mesh[], diagonal: number) {
    this.group.clear();
    this.copies = [];
    this.cut.material.uniforms.spacing.value = diagonal / 35;
    for (const source of meshes) {
      const back = new T.Mesh(source.geometry, this.back),
        front = new T.Mesh(source.geometry, this.front);
      back.matrixAutoUpdate = front.matrixAutoUpdate = false;
      back.renderOrder = -2;
      front.renderOrder = -1;
      this.copies.push({ source, back, front });
      this.group.add(back, front);
    }
    this.group.add(this.cut);
  }

  update(active: boolean, boxLimit?: T.Box3) {
    this.group.visible = active && this.copies.length > 0;
    if (!this.group.visible) return;
    const bounds = new T.Box3();
    const box = new T.Box3();
    for (const { source, back, front } of this.copies) {
      let visible = true;
      for (let node: T.Object3D | null = source; node; node = node.parent) if (!node.visible) visible = false;
      if (!source.geometry.boundingBox) source.geometry.computeBoundingBox();
      box.copy(source.geometry.boundingBox!).applyMatrix4(source.matrixWorld);
      visible = visible && box.intersectsPlane(this.plane) && (!boxLimit || box.intersectsBox(boxLimit));
      front.visible = back.visible = visible;
      if (!visible) continue;
      for (const clone of [front, back]) {
        clone.matrix.copy(source.matrixWorld);
        clone.matrixWorldNeedsUpdate = true;
      }
      bounds.union(box);
    }
    if (bounds.isEmpty()) {
      this.group.visible = false;
      return;
    }
    this.plane.projectPoint((boxLimit ?? bounds).getCenter(new T.Vector3()), this.cut.position);
    this.cut.quaternion.setFromUnitVectors(new T.Vector3(0, 0, 1), this.plane.normal);
    if (boxLimit) {
      const local = boxLimit
        .clone()
        .applyMatrix4(new T.Matrix4().makeRotationFromQuaternion(this.cut.quaternion).invert());
      const span = local.getSize(new T.Vector3());
      this.cut.scale.set(span.x, span.y, 1);
    } else this.cut.scale.setScalar(bounds.getSize(new T.Vector3()).length() * 1.01);
  }

  dispose() {
    this.group.removeFromParent();
    this.group.clear();
    this.copies = [];
    this.back.dispose();
    this.front.dispose();
    this.cut.geometry.dispose();
    this.cut.material.dispose();
  }
}

/** Reuse the source buffers and allocate the six extra stencil passes only on demand. */
export class SectionSet {
  readonly group = new T.Group();
  readonly box = new SectionBox();
  private readonly single: SectionCaps;
  private faces: SectionCaps[] = [];
  private meshes: T.Mesh[] = [];
  private diagonal = 1;
  constructor(plane: T.Plane) {
    this.single = new SectionCaps(plane);
    this.group.add(this.single.group);
    this.group.visible = false;
  }
  reset(meshes: T.Mesh[], diagonal: number) {
    this.meshes = meshes;
    this.diagonal = diagonal;
    this.single.reset(meshes, diagonal);
    for (const cap of this.faces) cap.dispose();
    this.faces = [];
    this.group.visible = false;
  }
  update(active: boolean, box: boolean) {
    if (active && box && !this.faces.length && this.meshes.length) {
      this.faces = this.box.planes.map((plane, i) => {
        const cap = new SectionCaps(plane, i - 7);
        cap.reset(this.meshes, this.diagonal);
        this.group.add(cap.group);
        return cap;
      });
    }
    this.single.update(active && !box);
    for (const cap of this.faces) cap.update(active && box, this.box.bounds);
    this.group.visible = this.single.group.visible || this.faces.some((cap) => cap.group.visible);
  }
  dispose() {
    this.single.dispose();
    for (const cap of this.faces) cap.dispose();
    this.faces = [];
    this.meshes = [];
    this.group.removeFromParent();
  }
}

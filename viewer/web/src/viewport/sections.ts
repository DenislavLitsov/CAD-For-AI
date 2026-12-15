import * as T from "three";

// Draw signed front/back crossing counts into stencil. The plane shades nonzero
// winding only, so through-holes and gaps between parts stay open as the cut moves.
export class SectionCaps {
  readonly group = new T.Group();
  private back: T.MeshBasicMaterial;
  private front: T.MeshBasicMaterial;
  private cut: T.Mesh<T.PlaneGeometry, T.ShaderMaterial>;
  private plane: T.Plane;
  private copies: { source: T.Mesh; front: T.Mesh; back: T.Mesh }[] = [];

  constructor(plane: T.Plane) {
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
    this.group.renderOrder = -1;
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

  update(active: boolean) {
    this.group.visible = active && this.copies.length > 0;
    if (!this.group.visible) return;
    const bounds = new T.Box3();
    const box = new T.Box3();
    for (const { source, back, front } of this.copies) {
      let visible = true;
      for (let node: T.Object3D | null = source; node; node = node.parent) if (!node.visible) visible = false;
      if (!source.geometry.boundingBox) source.geometry.computeBoundingBox();
      box.copy(source.geometry.boundingBox!).applyMatrix4(source.matrixWorld);
      visible = visible && box.intersectsPlane(this.plane);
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
    this.plane.projectPoint(bounds.getCenter(new T.Vector3()), this.cut.position);
    this.cut.quaternion.setFromUnitVectors(new T.Vector3(0, 0, 1), this.plane.normal);
    this.cut.scale.setScalar(bounds.getSize(new T.Vector3()).length() * 1.01);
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

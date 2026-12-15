import * as T from "three";

// Keep minor divisions readable in both projections, with conventional 1/2/5 steps.
export function gridSpacing(mmPerPixel: number) {
  const desired = Math.max(mmPerPixel * 15, 1e-12);
  const base = 10 ** Math.floor(Math.log10(desired));
  const n = desired / base;
  return base * (n < 1.5 ? 1 : n < 3.5 ? 2 : n < 7.5 ? 5 : 10);
}

// A small depth pass from below records the actual bottom of every visible
// part. It is independent of the camera, so an orbit never re-renders it.
export class Ground {
  revision = 0;
  private surface = new T.WebGLRenderTarget(256, 256);
  private depth = new T.MeshDepthMaterial({ side: T.DoubleSide });
  private fromBelow = new T.OrthographicCamera();
  private sources = new T.Scene();
  private copies = new Map<T.Mesh, T.Mesh>();
  private diagonal = 1;
  private refresh = 0;
  private ready = false;
  readonly mesh: T.Mesh<T.PlaneGeometry, T.ShaderMaterial>;

  constructor() {
    const material = new T.ShaderMaterial({
      depthWrite: false,
      transparent: true,
      uniforms: {
        spacing: { value: 1 },
        center: { value: new T.Vector2() },
        span: { value: 1 },
        minor: { value: new T.Color() },
        major: { value: new T.Color() },
        shadow: { value: this.surface.texture },
        gain: { value: 0 },
      },
      vertexShader: `
        varying vec2 local;
        void main(){
          local=position.xy;
          gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);
        }`,
      fragmentShader: `
        uniform vec2 center;
        uniform float spacing,span,gain;
        uniform vec3 minor,major;
        uniform sampler2D shadow;
        varying vec2 local;
        float rule(vec2 p){
          vec2 footprint=max(fwidth(p),vec2(1e-5));
          vec2 line=abs(fract(p+.5)-.5)/footprint;
          return (1.-smoothstep(.0,1.05,min(line.x,line.y)))*(1.-smoothstep(.16,.42,max(footprint.x,footprint.y)));
        }
        float contact(vec2 at){
          if(gain<=.0||any(greaterThan(abs(at-.5),vec2(.5))))return .0;
          vec2 d=vec2(1.7/256.,.0);
          float weight=texture2D(shadow,at).x;
          for(int i=0;i<8;i++){
            weight+=texture2D(shadow,at+d).x;
            weight+=texture2D(shadow,at+3.*d).x*.5;
            d=mat2(.707,.707,-.707,.707)*d;
          }
          return gain*pow(weight/13.,2.);
        }
        void main(){
          vec2 p=(local*span+center)/spacing;
          float fine=.58*rule(p),coarse=rule(p/5.);
          float fade=1.-smoothstep(.08,.5,length(local));
          float lines=max(fine,coarse)*fade;
          float ink=contact(.5+local*vec2(-4.,4.));
          float alpha=lines+(1.-lines)*ink;
          vec3 color=mix(minor,major,step(fine,coarse));
          gl_FragColor=vec4(color*lines*(1.-ink)/max(alpha,1e-5),alpha);
          #include <colorspace_fragment>
        }`,
    });
    this.mesh = new T.Mesh(new T.PlaneGeometry(), material);
    this.mesh.renderOrder = -2;
    this.mesh.visible = false;
  }

  private opacity = 0.35;
  theme(style: CSSStyleDeclaration) {
    const uniforms = this.mesh.material.uniforms;
    this.opacity = Number(style.getPropertyValue("--shadow-opacity").trim() || ".35");
    uniforms.minor.value.set(style.getPropertyValue("--grid-minor").trim() || "#d5dade");
    uniforms.major.value.set(style.getPropertyValue("--grid-major").trim() || "#b9c0c8");
  }

  reset(bounds: T.Box3, meshes: T.Mesh[]) {
    this.sources.clear();
    this.copies.clear();
    for (const source of meshes) {
      const clone = new T.Mesh(source.geometry, this.depth);
      clone.matrixAutoUpdate = false;
      this.copies.set(source, clone);
      this.sources.add(clone);
    }
    this.fit(bounds);
  }
  fit(bounds: T.Box3) {
    const d = (this.diagonal = bounds.getSize(new T.Vector3()).length() || 1);
    const { x, y } = bounds.getCenter(this.mesh.position);
    this.mesh.position.z = bounds.min.z - 0.001 * d;
    this.mesh.scale.setScalar(6 * d);
    this.mesh.material.uniforms.span.value = 6 * d;
    const r = 0.75 * d;
    const camera = this.fromBelow;
    camera.left = camera.bottom = -r;
    camera.top = camera.right = r;
    camera.near = 0;
    camera.far = 1.15 * d;
    camera.updateProjectionMatrix();
    camera.position.copy(this.mesh.position);
    camera.lookAt(x, y, bounds.max.z);
    this.changed();
  }

  changed() {
    this.revision++;
    this.ready = false;
    this.refresh = this.copies.size ? performance.now() + 140 : 0;
  }
  due(time: number) {
    return this.mesh.visible && this.refresh > 0 && time >= this.refresh;
  }
  get pending() {
    return this.mesh.visible && this.refresh > 0;
  }

  depthScene() {
    for (const [source, clone] of this.copies) {
      clone.visible = true;
      for (let o: T.Object3D | null = source; o; o = o.parent) if (!o.visible) clone.visible = false;
      clone.matrix.copy(source.matrixWorld);
      clone.matrixWorldNeedsUpdate = true;
    }
    return this.sources;
  }

  update(renderer: T.WebGLRenderer, camera: T.Camera, height: number, shade: boolean) {
    if (!this.mesh.visible) return;
    const uniforms = this.mesh.material.uniforms;
    const depth =
      camera instanceof T.OrthographicCamera
        ? 1
        : Math.max(
            this.diagonal * 1e-4,
            -this.mesh.position.clone().applyMatrix4(camera.matrixWorldInverse).z,
          );
    const step = gridSpacing((2 * depth) / (camera.projectionMatrix.elements[5] * Math.max(1, height)));
    uniforms.spacing.value = step;
    uniforms.center.value.set(this.mesh.position.x % (step * 5), this.mesh.position.y % (step * 5));
    if (this.due(performance.now())) {
      this.refresh = 0;
      if (shade) {
        const previous = renderer.getRenderTarget();
        renderer.setRenderTarget(this.surface);
        try {
          renderer.render(this.depthScene(), this.fromBelow);
          this.ready = true;
        } finally {
          renderer.setRenderTarget(previous);
        }
      }
    }
    if (shade && !this.ready && !this.refresh && this.copies.size) this.changed();
    uniforms.gain.value = shade && this.ready ? this.opacity : 0;
  }

  dispose() {
    this.mesh.removeFromParent();
    this.mesh.geometry.dispose();
    this.mesh.material.dispose();
    this.surface.dispose();
    this.depth.dispose();
    this.sources.clear();
    this.copies.clear();
  }
}

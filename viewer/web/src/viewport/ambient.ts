import * as T from "three";
import type { Ground } from "./ground";

// The optional pass only shades nearby *visible* surfaces. It never writes to the
// scene depth buffer or alters the materials used for picking and inspection.
export class Ambient {
  private surface?: T.WebGLRenderTarget;
  private normal = new T.MeshNormalMaterial({ flatShading: true, side: T.DoubleSide });
  private overlay = new T.Scene();
  private screen = new T.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  private timer?: number;
  private key = "";
  private settled = false;
  private cached = false;
  private quad = new T.Mesh(
    new T.PlaneGeometry(2, 2),
    new T.ShaderMaterial({
      transparent: true,
      depthTest: false,
      depthWrite: false,
      uniforms: {
        normals: { value: null },
        depths: { value: null },
        unproject: { value: new T.Matrix4() },
        projectionScale: { value: new T.Vector2() },
        radius: { value: 1 },
        perspective: { value: 1 },
      },
      vertexShader: `
      varying vec2 coord;
      void main(){
        coord=uv;
        gl_Position=vec4(position.xy,0.,1.);
      }
    `,
      fragmentShader: `
      varying vec2 coord;
      uniform sampler2D normals,depths;
      uniform mat4 unproject;
      uniform vec2 projectionScale;
      uniform float radius,perspective;
      vec3 point(vec2 pos,float z){
        vec4 v=unproject*vec4(pos*2.-1.,z*2.-1.,1.);
        return v.xyz/v.w;
      }
      void main(){
        float z=texture2D(depths,coord).x;
        if(z>=1.)discard;
        vec3 p=point(coord,z);
        vec3 n=normalize(texture2D(normals,coord).xyz*2.-1.);
        float depth=mix(1.,max(.000001,-p.z),perspective);
        vec2 span=projectionScale*(radius/depth);
        // Keep a finite footprint when the camera is inside a cavity.
        span*=min(1.,.09/max(.000001,max(span.x,span.y)));
        float shade=0.;
        vec2 direction=vec2(1.,0.);
        for(int i=0;i<24;i++){
          direction=mat2(-.73737,.67549,-.67549,-.73737)*direction;
          float d=(float(i)+1.)/24.;
          vec2 pos=coord+direction*span*d;
          if(any(lessThan(pos,vec2(0.)))||any(greaterThan(pos,vec2(1.))))continue;
          float sampleZ=texture2D(depths,pos).x;
          if(sampleZ>=1.)continue;
          vec3 delta=point(pos,sampleZ)-p;
          float dist=length(delta);
          if(dist<radius*.003||dist>=radius)continue;
          // Grazing-angle bias suppresses false shading on a flat face.
          float horizon=clamp(dot(n,delta)/dist-.055,0.,1.);
          shade+=horizon*(1.-smoothstep(.15,1.,dist/radius));
        }
        gl_FragColor=vec4(0.,0.,0.,min(.32,shade*.065));
      }
    `,
    }),
  );

  constructor(private invalidate: () => void) {
    this.quad.frustumCulled = false;
    this.overlay.add(this.quad);
  }

  reset() {
    window.clearTimeout(this.timer);
    this.key = "";
    this.settled = this.cached = false;
  }

  draw(
    renderer: T.WebGLRenderer,
    camera: T.PerspectiveCamera | T.OrthographicCamera,
    ground: Ground,
    bounds: T.Box3,
    enabled: boolean,
  ) {
    if (!enabled || bounds.isEmpty()) {
      if (this.key) this.reset();
      return;
    }
    const size = renderer.getDrawingBufferSize(new T.Vector2());
    const scale = Math.min(1, 1024 / Math.max(1, size.x, size.y));
    const w = Math.max(1, Math.round(size.x * scale)),
      h = Math.max(1, Math.round(size.y * scale));
    const key = [
      ground.revision,
      w,
      h,
      ...camera.projectionMatrix.elements,
      ...camera.matrixWorld.elements,
    ].join(",");
    if (key !== this.key) {
      this.reset();
      this.key = key;
      this.timer = window.setTimeout(() => {
        this.settled = true;
        this.invalidate();
      }, 160);
      return;
    }
    if (!this.settled) return;
    const previous = renderer.getRenderTarget();
    const clearing = renderer.autoClear;
    try {
      if (!this.cached) {
        if (!this.surface) {
          this.surface = new T.WebGLRenderTarget(w, h, {
            depthTexture: new T.DepthTexture(w, h, T.UnsignedIntType),
            minFilter: T.NearestFilter,
            magFilter: T.NearestFilter,
          });
        }
        this.surface.setSize(w, h);
        const cameraCopy = camera.clone();
        const distance = -bounds.getCenter(new T.Vector3()).applyMatrix4(camera.matrixWorldInverse).z;
        const diameter = bounds.getSize(new T.Vector3()).length() || 1;
        const isPerspective = camera instanceof T.PerspectiveCamera;
        cameraCopy.near = Math.max(camera.near, distance - diameter * 0.56);
        cameraCopy.far = Math.max(cameraCopy.near + diameter * 0.01, distance + diameter * 0.56);
        cameraCopy.updateProjectionMatrix();
        const scene = ground.depthScene();
        const prior = scene.overrideMaterial;
        try {
          scene.overrideMaterial = this.normal;
          renderer.setRenderTarget(this.surface);
          renderer.render(scene, cameraCopy);
        } finally {
          scene.overrideMaterial = prior;
          renderer.setRenderTarget(previous);
        }
        const u = this.quad.material.uniforms;
        u.normals.value = this.surface.texture;
        u.depths.value = this.surface.depthTexture;
        u.radius.value = 0.045 * diameter;
        u.perspective.value = isPerspective ? 1 : 0;
        u.unproject.value.copy(cameraCopy.projectionMatrixInverse);
        const m = cameraCopy.projectionMatrix.elements;
        u.projectionScale.value.set(m[0] * 0.5, m[5] * 0.5);
        this.cached = true;
      }
      renderer.autoClear = false;
      renderer.render(this.overlay, this.screen);
    } finally {
      renderer.autoClear = clearing;
    }
  }
  dispose() {
    this.reset();
    this.surface?.dispose();
    this.quad.geometry.dispose();
    this.quad.material.dispose();
    this.normal.dispose();
  }
}

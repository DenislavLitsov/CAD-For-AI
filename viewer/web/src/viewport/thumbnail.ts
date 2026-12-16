import * as T from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { loadView, type Version } from "../api/client";
import { dispose } from "./references";

export type RevisionImage = { image: string; coarse: boolean };

// One offscreen context per open page and one in-flight GLB. No camera, picking,
// visibility or saved thumbnail from the interactive viewer is changed.
export class ThumbnailRenderer {
  private renderer = new T.WebGLRenderer({ antialias: true, alpha: true });
  private loader = new GLTFLoader();
  private closed = false;
  constructor() {
    this.renderer.setSize(300, 180, false);
  }
  async render(model: string, version: Version, signal: AbortSignal): Promise<RevisionImage | undefined> {
    const { index, glb } = await loadView({ model, v: version.v }, signal, true);
    if (this.closed || signal.aborted) return;
    if (index.hash !== version.hash) throw new Error("Revision changed");
    const { scene } = await this.loader.parseAsync(glb, "");
    try {
      if (this.closed || signal.aborted) return;
      const box = new T.Box3().setFromObject(scene);
      if (box.isEmpty()) throw new Error("Empty revision");
      const center = box.getCenter(new T.Vector3());
      const radius = Math.max(0.001, box.getSize(new T.Vector3()).length() * 0.54);
      const camera = new T.OrthographicCamera(
        (-radius * 5) / 3,
        (radius * 5) / 3,
        radius,
        -radius,
        0.001,
        radius * 8,
      );
      camera.position.copy(center).addScaledVector(new T.Vector3(1, -1, 0.85).normalize(), radius * 3);
      camera.up.set(0, 0, 1);
      camera.lookAt(center);
      const sun = new T.DirectionalLight(0xfff9f2, 1.9);
      sun.position.set(1, -1, 2);
      const light = new T.HemisphereLight(0xf1f6ff, 0xa2b4c6, 1.7);
      const overrides = new Set<T.Material>();
      const material = new T.MeshStandardMaterial({
        color: 0xb3c3cf,
        side: T.DoubleSide,
        roughness: 0.72,
        metalness: 0.1,
      });
      scene.traverse((obj) => {
        if (obj instanceof T.Mesh) {
          for (const m of Array.isArray(obj.material) ? obj.material : [obj.material]) overrides.add(m);
          obj.material = material;
        } else if (obj instanceof T.Line || obj instanceof T.Points) {
          for (const m of Array.isArray(obj.material) ? obj.material : [obj.material])
            if ("color" in m && !m.vertexColors) m.color.setHex(0x465b78);
        }
      });
      for (const previous of overrides) previous.dispose();
      const stage = new T.Scene();
      stage.add(scene, sun, light);
      this.renderer.render(stage, camera);
      const image = this.renderer.domElement.toDataURL("image/png");
      if (this.renderer.getContext().isContextLost() || !image.startsWith("data:image/png;base64,"))
        throw Error("Graphics lost");
      return { image, coarse: index.tess.preview || index.tess.decimated || index.tess.coarsened };
    } finally {
      dispose(scene);
    }
  }
  close() {
    this.closed = true;
    this.renderer.dispose();
    this.renderer.forceContextLoss();
  }
}

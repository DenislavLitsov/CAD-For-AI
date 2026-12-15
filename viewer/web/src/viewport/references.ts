import * as T from "three";
import { planes, type Clip } from "./clipping.ts";
import type { Vec } from "../api/client.ts";

type View = { group?: T.Group; visible: boolean; pending?: symbol };

export function dispose(root: T.Object3D) {
  const geometries = new Set<T.BufferGeometry>();
  const materials = new Set<T.Material>();
  root.traverse((o) => {
    if (o instanceof T.Mesh || o instanceof T.Line || o instanceof T.Points) {
      geometries.add(o.geometry);
      for (const m of Array.isArray(o.material) ? o.material : [o.material]) materials.add(m);
    }
  });
  for (const geometry of geometries) geometry.dispose();
  for (const material of materials) material.dispose();
}

// References share the primary workspace's world axes, never the active pick,
// report or pose tables. Replace one model only after its new GLB is ready.
export class References {
  readonly group = new T.Group();
  private views = new Map<string, View>();
  private plane?: Clip;

  async load(id: string, origin: Vec, parse: () => Promise<T.Group>, signal?: AbortSignal) {
    if (signal?.aborted) return false;
    const pending = Symbol();
    const view = this.views.get(id) ?? { visible: true };
    this.views.set(id, view);
    view.pending = pending;
    try {
      const scene = await parse();
      if (signal?.aborted || view.pending !== pending || this.views.get(id) !== view) {
        dispose(scene);
        return false;
      }
      const root = scene.children[0];
      if (!root?.children.length) {
        dispose(scene);
        throw Error("The reference has no display geometry.");
      }
      const group = new T.Group();
      group.name = id;
      group.visible = view.visible;
      group.position.fromArray(origin);
      group.add(...root.children.slice());
      const base = { transparent: true, depthWrite: false, clippingPlanes: planes(this.plane) };
      const originals = new Set<T.Material>();
      group.traverse((o) => {
        if (!(o instanceof T.Mesh || o instanceof T.Line || o instanceof T.Points)) return;
        for (const m of Array.isArray(o.material) ? o.material : [o.material]) originals.add(m);
        if (o instanceof T.Mesh)
          o.material = new T.MeshBasicMaterial({
            ...base,
            color: 0x168d85,
            opacity: 0.23,
            side: T.DoubleSide,
          });
        else if (o instanceof T.Line)
          o.material = new T.LineBasicMaterial({ ...base, color: 0x127974, opacity: 0.72 });
        else
          o.material = new T.PointsMaterial({
            ...base,
            color: 0x168d85,
            opacity: 0.72,
            size: 3,
            sizeAttenuation: false,
          });
      });
      for (const m of originals) m.dispose();
      if (view.group) {
        this.group.remove(view.group);
        dispose(view.group);
      }
      this.group.add(group);
      view.group = group;
      return true;
    } finally {
      if (view.pending === pending) {
        view.pending = undefined;
        if (!view.group && this.views.get(id) === view) this.views.delete(id);
      }
    }
  }

  clip(plane?: Clip) {
    if (this.plane === plane) return;
    this.plane = plane;
    this.group.traverse((o) => {
      if (o instanceof T.Mesh || o instanceof T.Line || o instanceof T.Points) {
        o.material.clippingPlanes = planes(plane);
        o.material.needsUpdate = true;
      }
    });
  }
  show(id: string, visible: boolean) {
    const view = this.views.get(id);
    if (!view) return;
    view.visible = visible;
    if (view.group) view.group.visible = visible;
  }
  remove(id: string) {
    const group = this.views.get(id)?.group;
    this.views.delete(id);
    if (group) {
      this.group.remove(group);
      dispose(group);
    }
  }
  clear() {
    for (const id of this.views.keys()) this.remove(id);
  }
}

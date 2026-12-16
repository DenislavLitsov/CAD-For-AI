import { useEffect, useRef, useState, type RefObject } from "react";
import { Eye, EyeOff, Layers, X } from "lucide-react";
import { loadView, type Saved } from "./api/client";
import type { Stage } from "./viewport/scene";

type Layer = { id: string; hidden: boolean; busy: boolean };

// Keep state outside the collapsible project panel. References are pinned to an
// immutable version and never become the target of an edit or a selection.
export function useReferences(stage: RefObject<Stage | null>, current?: string) {
  const [layers, setLayers] = useState<Layer[]>([]);
  const [error, setError] = useState("");
  const requests = useRef(new Map<string, AbortController>());
  useEffect(() => {
    const active = requests.current;
    return () => {
      for (const pending of active.values()) pending.abort();
    };
  }, []);
  useEffect(() => {
    for (const layer of layers) {
      if (!layer.busy) stage.current?.showReference(layer.id, !layer.hidden && layer.id !== current);
    }
  }, [current, layers]);
  function remove(id: string) {
    requests.current.get(id)?.abort();
    requests.current.delete(id);
    stage.current?.removeReference(id);
    setLayers((prev) => prev.filter((l) => l.id !== id));
  }
  async function add(model: Saved, onFailure?: (message: string) => void) {
    const latest = model.versions.at(-1),
      view = stage.current;
    if (!view || !latest) return;
    const id = model.name + "@v" + latest.v;
    if (layers.some((l) => l.id === id) || requests.current.has(id)) return;
    const request = new AbortController();
    requests.current.set(id, request);
    setError("");
    setLayers((prev) => [...prev, { id, busy: true, hidden: false }]);
    try {
      const { index, glb } = await loadView({ model: model.name, v: latest.v }, request.signal);
      if (request.signal.aborted) return;
      if (index.hash !== latest.hash) throw Error("The reference changed. Reopen this revision.");
      await view.reference(id, index, glb, request.signal);
      if (request.signal.aborted) return;
      setLayers((prev) => prev.map((l) => (l.id === id ? { ...l, busy: false } : l)));
    } catch (e) {
      if (request.signal.aborted) return;
      const message = e instanceof Error ? e.message : "Unable to show this reference.";
      setError(message);
      onFailure?.(message);
      remove(id);
    } finally {
      if (requests.current.get(id) === request) requests.current.delete(id);
    }
  }
  const toggle = (id: string) =>
    setLayers((prev) => prev.map((l) => (l.id === id ? { ...l, hidden: !l.hidden } : l)));
  return { add, remove, toggle, layers, error };
}

export function ReferenceLayers({
  reference,
  models,
  current,
}: {
  reference: ReturnType<typeof useReferences>;
  models: Saved[];
  current?: string;
}) {
  if (models.length < 2 && !reference.layers.length) return null;
  const candidates = models.filter((m) => {
    const id = m.name + "@v" + m.versions.at(-1)?.v;
    return id !== current && !reference.layers.some((l) => l.id === id);
  });
  return (
    <details className="reference-layers">
      <summary>Reference models ({reference.layers.length})</summary>
      <p>Show other saved models at their own coordinates. Picks and edits stay on the main model.</p>
      {reference.layers.map((layer) => (
        <div className="part-row" key={layer.id}>
          <button
            className="row"
            aria-label={(layer.hidden ? "Show " : "Hide ") + layer.id}
            disabled={layer.busy || layer.id === current}
            onClick={() => reference.toggle(layer.id)}
          >
            {layer.hidden || layer.id === current ? <EyeOff /> : <Eye />}
            <span>
              {layer.id}
              {layer.busy ? " · Loading…" : layer.id === current ? " · Main" : ""}
            </span>
          </button>
          <button aria-label={"Remove " + layer.id} onClick={() => reference.remove(layer.id)}>
            <X />
          </button>
        </div>
      ))}
      {reference.error && <p role="alert">{reference.error}</p>}
      {candidates.map((model) => (
        <button
          key={model.name}
          className="row"
          onClick={() => void reference.add(model)}
          aria-label={"Add reference " + model.name}
        >
          <Layers />
          <span>
            Add {model.name} · v{model.versions.at(-1)?.v}
          </span>
        </button>
      ))}
    </details>
  );
}

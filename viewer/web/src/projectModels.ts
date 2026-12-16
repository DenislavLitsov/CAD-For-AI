import type { Saved } from "./api/client";

// Keep the newest unseen save per model even after a short-lived notice
// disappears. Never let a delayed load or an older event clear a newer mark.
export function trackRevision(unseen: Map<string, number>, model: string, version?: number, read = false) {
  const pending = unseen.get(model);
  if (read || version === undefined) {
    if (pending === undefined || (version !== undefined && pending > version)) return unseen;
    const next = new Map(unseen);
    next.delete(model);
    return next;
  }
  if (!Number.isSafeInteger(version) || version < 1 || (pending ?? 0) >= version) return unseen;
  const next = new Map(unseen);
  next.delete(model);
  next.set(model, version);
  if (next.size > 256) next.delete(next.keys().next().value!);
  return next;
}

export function isConstructionStep(model: Saved) {
  // A user revision under a former step name promotes the whole history.
  return model.versions.length > 0 && model.versions.every((row) => row.intermediate === true);
}

export function mainModel(models: Saved[]) {
  // Never pick a transient generator step on the way to a finished assembly.
  const visible = models.filter((model) => !isConstructionStep(model));
  const recent = visible.sort((a, b) => b.versions.at(-1)!.time - a.versions.at(-1)!.time)[0];
  const result = recent?.versions.at(-1)?.result;
  if (!result || recent.kind === "asm") return recent;
  return visible.find((m) => m.kind === "asm" && m.versions.at(-1)?.result === result) ?? recent;
}

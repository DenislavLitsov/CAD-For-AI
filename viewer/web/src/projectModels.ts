import type { Saved } from "./api/client";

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

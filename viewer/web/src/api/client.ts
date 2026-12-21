import { track, type OnTransfer } from "./transfer";

export type Vec = [number, number, number];
export type Pose = Record<string, number>;
export type MousePreset = "orbit" | "pan" | "middle";
export type Prefs = { theme: "system" | "light" | "dark"; shortcuts: boolean; mouse?: MousePreset };
export type Source = { model: string; v: number } | { file: string; expected?: string };
export type Version = {
  v: number;
  hash: string;
  kind: string;
  op: string;
  time: number;
  intermediate?: boolean;
  result?: string | null;
};
export type Saved = { name: string; kind: string; versions: Version[] };
export type Trashed = Pick<Version, "v" | "hash" | "kind"> & { name: string };
export type Selection = {
  kind: string;
  ref: string;
  at_mm: Vec;
  normal?: Vec;
  type?: string;
  area_mm2?: number;
  radius_mm?: number;
};
export type Note = {
  id: string;
  hash: string;
  no: number;
  model: string;
  v: number;
  verified: boolean;
  status: string;
  ref: string;
  text: string;
  reply?: string;
  thread?: {
    role: "user" | "agent";
    by: string;
    text: string;
    status: "open" | "answered" | "done" | null;
    t: number | null;
  }[];
  at_mm: Vec;
  pose: Pose;
};
export type Job = {
  id: string;
  op: string;
  inputs: Record<string, string>;
  verdict?: string;
  findings: number;
};
export type BackgroundJob = {
  id: string;
  op: string;
  state: "queued" | "running" | "done" | "cancelled" | "failed";
  progress: number | null;
  updated: number;
  stale: boolean;
  result: string | null;
  error: string | null;
};
export type Client = {
  name: string;
  here: boolean;
  following: boolean;
  folder: string;
  scripts?: boolean;
  plugins?: boolean;
  engine?: string;
};
export type WorkspaceEvent = {
  ev: string;
  call?: string;
  job?: string;
  op?: string;
  by?: { client?: string; via?: string };
  name?: string;
  v?: number;
  race?: boolean;
  trashed?: boolean;
  ok?: boolean;
  error?: string;
  ms?: number;
};
export type Snapshot = {
  focus?: import("../FocusCallout").FocusItem | null;
  problem?: string | null;
  home: boolean;
  engine: { version: string; protocol: number };
  projectsEnabled: boolean;
  canCopy: boolean;
  inst: string;
  seq: number;
  folder: {
    root: string;
    name: string;
    writable: boolean;
    file?: string;
    trusted?: boolean;
    restricted?: string[];
    syncHint?: boolean;
  };
  ai: { active: boolean; sessions: Client[]; busy: Client[] };
  models: Saved[];
  trash?: Trashed[];
  files: { path: string; bytes: number; generation: string }[];
  results: Job[];
  background?: BackgroundJob[];
  selection: {
    rev: number;
    active: boolean;
    items: Selection[];
    verified?: boolean;
    model?: string;
    hash?: string;
    v?: number;
  };
  notes: { rev: number; notes: Note[] };
};
export type Table = { cols: string[]; rows: unknown[][] };
export type Index = {
  plate?: { version: 1; bed_mm: Vec; gap_mm: number; edge_mm: number };
  hash: string;
  q: string;
  kind: string;
  bbox_mm: number[];
  origin_mm: Vec;
  faces: Table;
  edges: Table;
  vertices: Table;
  parts: Table;
  joints: Table;
  tess: {
    tris: number;
    preview: boolean;
    coarsened: boolean;
    decimated: boolean;
  };
  warn: string[];
  unsupported: boolean;
};
export type Face = {
  name: string;
  prim: number;
  start: number;
  count: number;
  area_mm2: number;
  type: string | null;
  normal: Vec | null;
  centroid_mm: Vec;
  radius_mm: number | null;
};
export type Joint = {
  name: string;
  kind: string;
  parent: string;
  child: string;
  origin_mm: Vec;
  axis: Vec;
  range: [number, number] | null;
  home: number;
  unit: string;
  driver: string | null;
  ratio: number | null;
  offset: number | null;
};
export type ReportDistance = {
  a_mm: Vec;
  b_mm: Vec;
  distance_mm: number;
  abs_mm?: number;
  mode: "min" | "max";
};
export type Overlay = {
  result: string;
  dimension?: ReportDistance;
  pair?: [string, string];
  min_gap_mm?: number;
  max_overlap_mm3?: number;
  poses?: number;
  first_contact_deg?: number;
  first_contact_mm?: number;
  first_contact_path_ratio?: number;
  first_contact_pose?: Pose;
  first_contact_pair?: [string, string];
  first_overlap_pose?: Pose;
  first_overlap_pair?: [string, string];
  first_overlap_path_ratio?: number;
  first_overlap_mm3?: number;
  min_gap_lower_mm?: number;
  max_step_deg?: number;
  max_step_mm?: number;
  max_relative_travel_mm?: number;
  unresolved_intervals?: number;
  review_interval?: { from_pose: Pose; to_pose: Pose; pair: [string, string]; travel_mm: number };
  op: string;
  summary: string;
  model: string;
  verdict?: string;
  pose: Pose;
  checks: { id: string; status: string; value: unknown; unit: string }[];
  findings: { code: string; hint: string; ref?: string; at?: Vec; sev?: string }[];
};
export function records<T>(table: Table): T[] {
  return table.rows.map((row) => Object.fromEntries(table.cols.map((key, i) => [key, row[i]])) as T);
}

const prefix = "/api/v1/";
let key = sessionStorage.getItem("viewer-session") || "";
class SessionEnded extends Error {}

async function call(path: string, init: RequestInit = {}) {
  if (!path.startsWith(prefix) || path.includes("..") || path.includes("\\")) throw Error("Invalid viewer path.");
  const headers = new Headers(init.headers);
  if (key) headers.set("X-CadForAI-Session", key);
  const response = await fetch(path, {
    ...init,
    headers,
    mode: "same-origin",
    redirect: "error",
    // A no-referrer policy can turn the Origin of a same-origin POST into
    // "null". Keep the strict local origin check and never send a page path,
    // query or launch code. External requests and redirects remain forbidden.
    referrerPolicy: init.method && init.method !== "GET" ? "origin" : "no-referrer",
    cache: "no-store",
  });
  if (!response.ok) {
    const failure = await response.json().catch(() => ({}));
    const err = failure.error;
    if (response.status === 401 && path !== prefix + "session")
      throw new SessionEnded(
        "This tab is disconnected. The project changed or the session expired. Open a fresh viewer link.",
      );
    if (response.status === 410 && err?.code === "E_WS_GONE") throw new SessionEnded(err.msg);
    throw Error(
      err ? [err.msg, err.fix].filter(Boolean).join(" ") : "Viewer request failed (" + response.status + ").",
    );
  }
  return response;
}

export async function api<T>(route: string, data?: unknown, signal?: AbortSignal): Promise<T> {
  const hasBody = data !== undefined;
  const init: RequestInit = {
    method: hasBody ? (["selection", "prefs", "thumbnail"].includes(route) ? "PUT" : "POST") : "GET",
    signal,
    headers: hasBody ? { "Content-Type": "application/json" } : {},
    body: hasBody ? JSON.stringify(data) : undefined,
  };
  const read = async (): Promise<T> => (await call(prefix + route, init)).json();
  try {
    return await read();
  } catch (error) {
    // Fetch signals a lost connection with TypeError. An edit may already
    // have committed when its reply is lost. Never resubmit it on this path.
    if (!(error instanceof TypeError) || signal?.aborted) throw error;
    if (hasBody)
      throw Error("The viewer lost the response. Check the current state before repeating this action.");
    // One fresh connection for a read only. Keep the original credentials
    // and cancellation signal. HTTP errors and invalid JSON do not retry.
    return read();
  }
}

export async function connect() {
  const code = new URLSearchParams(location.search).get("t");
  if (code) {
    history.replaceState(null, "", location.pathname);
    key = (await api<{ secret: string }>("session", { code })).secret;
    sessionStorage.setItem("viewer-session", key);
  }
  return api<Snapshot>("state");
}

export async function switchProject(
  data:
    | { new: string }
    | { recent: string }
    | { path: string }
    | { file: string }
    | { newSample: true }
    | { copy: string; new: string; expected: string },
): Promise<void> {
  const { secret } = await api<{ secret: string }>("project", data);
  // Only the new document may use this secret. Pending callbacks on this page
  // keep their revoked credentials and cannot write into another workspace.
  sessionStorage.setItem("viewer-session", secret);
  location.reload();
}

export async function diagnostics() {
  return (await call(prefix + "diagnostics")).text();
}

export async function upload(file: File, signal?: AbortSignal): Promise<{ file: string; name: string }> {
  const result = await call(prefix + "upload?name=" + encodeURIComponent(file.name), {
    method: "POST",
    body: file,
    signal,
  });
  return result.json();
}

export type OutputReport = {
  plate_parts?: number;
  slicer?: "orca" | "prusa";
  review?: string;
  profile?: Record<string, string | number | boolean>;
  config_hash?: string;
  warnings: string[];
  tris?: number;
  layers?: number;
  time_s?: number | null;
  filament_g?: number | null;
  version?: string;
};

export type PrintOptions = Source & { expected: string; pose: Pose; part?: string } & (
    { format: "stl" | "3mf" } | { slicer: "orca" | "prusa"; profile?: Record<string, string | number | boolean> }
  );

export async function fetchLayer(id: string, index: number, signal: AbortSignal) {
  if (!/^[a-f0-9]{32}$/.test(id) || !Number.isSafeInteger(index) || index < 0) throw Error("Invalid layer.");
  const response = await call(prefix + "slice-review/" + id + "/" + index, { signal });
  return new Float32Array(await response.arrayBuffer());
}

export async function prepareOutput(options: PrintOptions, signal: AbortSignal, progress?: OnTransfer) {
  const slicing = "slicer" in options;
  const response = await call(prefix + (slicing ? "slice" : "export"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(options),
    signal,
  });
  const report: OutputReport = JSON.parse(response.headers.get("X-CadForAI-Report") ?? "null");
  const expected = slicing ? "application/octet-stream" : options.format === "3mf" ? "model/3mf" : "model/stl";
  if (response.headers.get("content-type") !== expected || !Array.isArray(report?.warnings))
    throw Error("Unexpected output from the CAD engine.");
  const blob = await track(response, progress).blob();
  if (!blob.size) throw Error("The generated file was empty.");
  return { blob, report };
}

export async function loadView<T = never>(
  src: Source,
  signal: AbortSignal,
  progressive = false,
  progress?: OnTransfer,
  reuse?: (hash: string, quality: string) => T | undefined,
) {
  const paths = await api<{
    index: string;
    glb: string;
    hash: string;
    q: string;
    preview?: boolean;
  }>("view", progressive ? { ...src, progressive: true } : src, signal);
  // Always ask the current server to resolve the revision and validate its index.
  // A preview or private file can never supply the geometry of a saved revision.
  const cached = "model" in src && !paths.preview ? reuse?.(paths.hash, paths.q) : undefined;
  const [index, glb] = await Promise.all([
    call(paths.index, { signal }).then((r): Promise<Index> => r.json()),
    cached ?? call(paths.glb, { signal }).then((r) => track(r, progress).arrayBuffer()),
  ]);
  if (index.hash !== paths.hash || index.q !== paths.q)
    throw Error("The display index belongs to a different revision.");
  if (!!index.tess.preview !== !!paths.preview || (index.tess.preview && !progressive))
    throw Error("The requested display quality is unavailable.");
  if (index.unsupported)
    throw Error("This model kind has no 3D display yet. Inspect its result with cadforai show.");
  return { index, glb };
}

export async function watch(
  initial: Snapshot,
  signal: AbortSignal,
  refresh: () => Promise<void>,
  setOnline: (on: boolean) => void,
  onEvent?: (entry: WorkspaceEvent) => void,
) {
  let cursor = initial.inst + ":" + initial.seq;
  while (!signal.aborted) {
    try {
      const events = await call(prefix + "events", {
        signal,
        headers: { "Last-Event-ID": cursor },
      });
      const reader = events.body!.pipeThrough(new TextDecoderStream()).getReader();
      setOnline(true);
      await refresh();
      let pending = "";
      while (!signal.aborted) {
        const { value, done } = await reader.read();
        if (done) break;
        const messages = (pending + value).split("\n\n");
        pending = messages.pop()!;
        let changed = false;
        for (const msg of messages) {
          const id = msg.match(/^id: (.*)$/m);
          if (id) cursor = id[1];
          const json = msg.match(/^data: (.*)$/m);
          if (json && onEvent) {
            const event = JSON.parse(json[1]);
            if (event && typeof event.ev === "string") onEvent(event);
          }
          if (/^event: (model|gc|trash|result|selection|notes|views|reset|files|sessions|focus|jobs)$/m.test(msg))
            changed = true;
        }
        if (changed) await refresh();
      }
    } catch (e) {
      if (signal.aborted) return;
      setOnline(false);
      if (e instanceof SessionEnded) throw e;
    }
    if (!signal.aborted) await new Promise((resolve) => setTimeout(resolve, 1500));
  }
}

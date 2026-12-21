import { useState, useEffect, useRef, useMemo, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import {
  Box,
  Bookmark,
  Expand,
  Shrink,
  Search,
  Boxes,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  Copy,
  Cuboid,
  Download,
  Eye,
  EyeOff,
  FileBox,
  FolderKanban,
  FolderOpen,
  Grid3X3,
  Images,
  House,
  Layers,
  LayoutGrid,
  Maximize,
  MessageSquare,
  Moon,
  MousePointer2,
  PanelLeft,
  PanelRight,
  PenLine,
  Printer,
  RotateCcw,
  Ruler,
  ScanLine,
  Scissors,
  Sun,
  Trash2,
  Undo2,
  Upload,
  X,
} from "lucide-react";
import {
  connect,
  api,
  watch,
  loadView,
  records,
  upload,
  type Selection,
  type Saved,
  type Prefs,
  type MousePreset,
  type Snapshot,
  type Source,
  type Index,
  type Vec,
  type Joint,
  type Pose,
  type Note,
  type Overlay,
} from "./api/client";
import { Stage, defaults, type Pin } from "./viewport/scene";
import { Progress } from "./Progress";
import { bytes, type Transfer } from "./api/transfer";
import { Comparison } from "./Comparison";
import { SurfaceChecks } from "./SurfaceChecks";
import { SolverField } from "./SolverField";
import { SurfaceAppearance } from "./SurfaceAppearance";
import { original as originalAppearance, appearances, type Appearance } from "./viewport/appearance";
import { MotionReport } from "./MotionReport";
import { BoxLimits, initialBox } from "./SectionBox";
import type { Mapped } from "./viewport/surfaceMap";
import { LiveChanges, SideBySide, type Pair, type Revisions } from "./SideBySide";
import { FaceAnalysis, SectionAnalysis } from "./Inspection";
import { SaveVersion } from "./SaveVersion";
import { ConnectClient } from "./ConnectClient";
import { ViewerSessions } from "./ViewerSessions";
import { RevisionGallery } from "./RevisionGallery";
import { isConstructionStep, mainModel } from "./projectModels";
import { NewProjectCopy, Projects } from "./Projects";
import { ActivityLog, useActivity } from "./Activity";
import { AskAI, Faces, StarterPrompts, validPoint } from "./Review";
import { Joints, range } from "./Joints";
import { ReferenceLayers, useReferences } from "./References";
import type { PickFilter } from "./viewport/features";
import { ExportImage } from "./ExportImage";
import { FocusCallout, type FocusItem } from "./FocusCallout";
import { KeyboardHelp } from "./KeyboardHelp";
import { SavedViews, type Capture, type BookmarkView } from "./SavedViews";
import { Commands } from "./Commands";
import type { Command } from "./commandSearch";
import { ChangeDialog, OutputDialog, RemoveButton, type ChangeRequest, type OutputRequest } from "./ModelActions";
import { PlateEditor } from "./plate/PlateEditor";
import type { StartPlate, SavedPlate, Destination, Checked } from "./plate/layout";
import "@fontsource-variable/inter";
import "@fontsource-variable/geist-mono";
import "../../prototype/css/tokens.css";
import "./style.css";
import "./Contrast.css";

type Target = { model: string; v?: number } | { file: string; name: string };
type Tool = "select" | "measure" | "pin";
type Panel = "Details" | "Notes" | "Checks";
const systemTheme = matchMedia("(prefers-color-scheme: dark)");
const canDisplayField = (op: string) => /^fe\.(voxel_static|tet_static|modal|thermal|buckling)@/.test(op);
const fmt = (n: number) => n.toLocaleString("en-US", { maximumFractionDigits: 4 });
const label = (s: string) => s.replaceAll("_", " ");
function findingLetter(i: number): string {
  return (i >= 26 ? findingLetter(Math.floor(i / 26) - 1) : "") + String.fromCharCode(65 + (i % 26));
}
const fmtPoint = (xyz: Vec) => xyz.map(fmt).join(", ");
const title = (t: Target | null) => t && ("model" in t ? t.model : t.name);
const human = (err: unknown) => (err instanceof Error ? err.message : String(err));
const dist = (a: Vec, b: Vec) => Math.hypot(...a.map((v, i) => v - b[i]));
const webAccept = ".stl,.step,.stp,.brep,.iges,.igs,.3mf,.ply,.off,.dxf,.xyz,.pts,.obj,.glb,.gltf";

function Button({
  name,
  icon,
  click,
  active,
  disabled,
  children,
}: {
  name: string;
  icon: ReactNode;
  click: () => void;
  active?: boolean;
  disabled?: boolean;
  children?: ReactNode;
}) {
  return (
    <button
      type="button"
      className={"tool" + (active ? " active" : "")}
      aria-label={name}
      title={name}
      aria-pressed={active}
      disabled={disabled}
      onClick={click}
    >
      {icon}
      {children}
    </button>
  );
}

function Conversation({ note }: { note: Note }) {
  const messages = note.thread ?? [];
  if (!note.verified) return null;
  if (!messages.length) return note.reply ? <p className="reply">{note.reply}</p> : null;
  const render = (message: (typeof messages)[number], i: number) => (
    <div key={i} className={message.role === "user" ? "follow-up" : "reply"}>
      <small>
        {message.role === "user" ? "Your follow-up" : "Reply · " + message.by}
        {message.status === "done" ? " · marked done" : ""}
      </small>
      <p>{message.text}</p>
    </div>
  );
  const earlier = messages.length - 2;
  return (
    <div className="note-conversation" aria-label={"Conversation on note " + note.no} role="group">
      {earlier > 0 && (
        <details>
          <summary>{earlier} earlier {earlier === 1 ? "message" : "messages"}</summary>
          {messages.slice(0, earlier).map(render)}
        </details>
      )}
      {messages.slice(-2).map(render)}
    </div>
  );
}

function App({ retryGraphics, stopped }: { retryGraphics: () => void; stopped: () => void }) {
  const activity = useActivity();
  const [filter, setFilter] = useState<PickFilter>("face");
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [target, setTarget] = useState<Target | null>(null);
  const [changeRequest, setChangeRequest] = useState<ChangeRequest>();
  const [outputRequest, setOutputRequest] = useState<OutputRequest>();
  const [bedEditor, setBedEditor] = useState<StartPlate>();
  const [index, setIndex] = useState<Index>();
  const [dimensions, setDimensions] = useState<{ bounds: number[]; approximate: boolean }>();
  const [error, setError] = useState("");
  const [work, setBusy] = useState("Connecting to local engine");
  const [reading, setReading] = useState<{ label: string; started: number }>();
  const uploadRequest = useRef<AbortController | null>(null);
  const busy = reading?.label ?? work;
  const [loading, setLoading] = useState<{
    stop: () => void;
    started: number;
    phase: string;
    transfer?: Transfer;
  }>();
  const pausedPreview = useRef<{ source: string; hash: string } | null>(null);
  const [online, setOnline] = useState(false);
  const [disconnected, setDisconnected] = useState(false);
  const [graphicsUnavailable, setGraphicsUnavailable] = useState(false);
  const [left, setLeft] = useState(innerWidth > 1100);
  const [right, setRight] = useState(innerWidth > 830);
  const [tab, setTab] = useState<Panel>("Details");
  const [projects, setProjects] = useState(false);
  const [gallery, setGallery] = useState<Saved>();
  const [prefs, setPrefs] = useState<Prefs>({
    theme: "system",
    shortcuts: true,
  });
  const [systemDark, setSystemDark] = useState(systemTheme.matches);
  const dark = prefs.theme === "system" ? systemDark : prefs.theme === "dark";
  const shortcut = (name: string, key: string) => (prefs.shortcuts ? name + " (" + key + ")" : name);
  const [selection, setSelection] = useState<Selection>();
  const [hover, setHover] = useState("");
  const [outside, setOutside] = useState(false);
  const [flags, setFlags] = useState(defaults);
  const [shading, setShading] = useState(false);
  const [appearance, setAppearance] = useState<Appearance>(originalAppearance);
  const [viewCapture, setViewCapture] = useState<Capture>();
  const [focusMode, setFocusMode] = useState(false);
  const [palette, setPalette] = useState(false);
  const [ortho, setOrtho] = useState(false);
  const [tool, setTool] = useState<Tool>("select");
  const [points, setPoints] = useState<Vec[]>([]);
  const [measuredFaces, setMeasuredFaces] = useState<string[]>([]);
  const [sectionStats, setSectionStats] = useState(false);
  const [boxRequest, setBoxRequest] = useState(0);
  const [draft, setDraft] = useState("");
  const [pose, setPose] = useState<Pose>({});
  const [play, setPlay] = useState<string>();
  const [explode, setExplode] = useState(0);
  const [hidden, setHidden] = useState(new Set<string>());
  const [overlay, setOverlay] = useState<Overlay>();
  const [pickedFinding, setPickedFinding] = useState<string>();
  const overlayRequest = useRef<AbortController | null>(null);
  const [showPins, setShowPins] = useState(true);
  const [copied, setCopied] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [moveAI, setMoveAI] = useState(false);
  const [editNote, setEditNote] = useState<{ original: Note; revision: number; mode: "edit" | "comment" }>();
  const [draftAt, setDraftAt] = useState<{
    model: string;
    v: number;
    hash: string;
    pose: Pose;
    pick: Selection;
    camera?: ReturnType<Stage["cameraState"]>;
  }>();
  const [savingNote, setSavingNote] = useState(false);
  const [deletedNotes, setDeletedNotes] = useState<{ token: string; no: number; expires: number }[]>([]);
  const lastDeleted = deletedNotes.at(-1);
  useEffect(() => {
    if (!lastDeleted) return;
    const timer = setTimeout(
      () => setDeletedNotes((old) => old.filter((row) => row.expires * 1000 > Date.now())),
      Math.max(0, Math.ceil(lastDeleted.expires * 1000 - Date.now())),
    );
    return () => clearTimeout(timer);
  }, [lastDeleted]);
  const [editText, setEditText] = useState("");
  const [confirm, setConfirm] = useState<Note>();
  const editing = useRef<{ model: string; v: number } | null>(null);
  const pendingNote = useRef<Note | null>(null);
  const pendingFocus = useRef<FocusItem | null>(null);
  const [followingCamera, setFollowingCamera] = useState(false);
  const seenCallout = useRef("");
  const inspector = useRef<HTMLElement>(null);
  const stage = useRef<Stage | null>(null),
    canvas = useRef<HTMLCanvasElement>(null),
    cube = useRef<HTMLDivElement>(null),
    file = useRef<HTMLInputElement>(null);
  const last = useRef<{ model: string; v: number; index: Index } | undefined>(undefined);
  const [failedUpdate, setFailedUpdate] = useState<{ requested: Target; v: number }>();
  const [previousDisplay, setPreviousDisplay] = useState<number>();
  const [recentChanges, setRecentChanges] = useState<Revisions>();
  const [comparePair, setComparePair] = useState<Pair>();
  const [mapRequest, setMapRequest] = useState<{ mode: Mapped["mode"] }>();
  const [refining, setRefining] = useState(false);
  const [selectionReminder, setSelectionReminder] = useState("");
  const latestState = useRef(0);
  const revision = useRef(0);
  const writes = useRef(Promise.resolve());
  const pointers = useRef(new Set<number>());
  const pendingState = useRef(false);
  const current = snapshot?.models.find((m) => m.name === (target && "model" in target ? target.model : ""));
  const v = target && "model" in target ? (target.v ?? current?.versions.at(-1)?.v) : undefined;
  const source: Source | undefined =
    target && "file" in target ? { file: target.file } : current && v ? { model: current.name, v } : undefined;
  const generation =
    source && "file" in source ? snapshot?.files.find((row) => row.path === source.file)?.generation : undefined;
  const [reload, setReload] = useState(0);
  const sourceKey = JSON.stringify([source, generation, reload]);
  const inspected = source && "file" in source ? { ...source, expected: index?.hash } : source;
  const modelRef = current?.name + "@v" + v;
  const reference = useReferences(stage, modelRef);
  const activeVersion = current?.versions.find((row) => row.v === v);
  const linked = !!(
    snapshot?.folder.writable &&
    current &&
    index &&
    last.current?.model === current.name &&
    last.current.v === v &&
    activeVersion?.hash === index.hash &&
    !busy
  );
  const joints = useMemo(() => (index ? records<Joint>(index.joints) : []), [index]);
  const span = index ? Math.hypot(...index.bbox_mm.slice(0, 3).map((lo, i) => index.bbox_mm[i + 3] - lo)) : 1;
  const parts = useMemo(() => (index ? records<{ name: string; hue: number }>(index.parts) : []), [index]);
  const notes = snapshot?.notes.notes || [];
  const editingNow = editNote && notes.find((n) => n.id === editNote.original.id);
  const editConflict =
    !!editNote &&
    (!editingNow ||
      !editingNow.verified ||
      (editNote.revision !== snapshot?.notes.rev &&
        JSON.stringify(editingNow) !== JSON.stringify(editNote.original)));
  const commenting = editNote?.mode === "comment";
  const dirty = Boolean(draft.trim() || (editNote && editText !== (commenting ? "" : editNote.original.text)));
  const draftAvailable =
    draftAt &&
    snapshot?.folder.writable &&
    snapshot.models.some(
      (m) => m.name === draftAt.model && m.versions.some((r) => r.v === draftAt.v && r.hash === draftAt.hash),
    );
  const archiveName = draftAt?.model ?? editNote?.original.model;
  const archivedDraft = snapshot?.trash?.find((row) => row.name === archiveName);
  editing.current = draftAt
    ? { model: draftAt.model, v: draftAt.v }
    : dirty && editNote
      ? { model: editNote.original.model, v: editNote.original.v }
    : dirty && current && v
      ? { model: current.name, v }
      : null;
  const beforeLeave = () => {
    if (savingNote || (dirty && !window.confirm("Discard your unsaved note and continue?"))) return false;
    setDraft("");
    setDraftAt(undefined);
    setEditNote(undefined);
    setEditText("");
    return true;
  };
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  const results = [...(snapshot?.results || [])]
    .reverse()
    .filter(
      (row) =>
        current &&
        !row.op?.startsWith("viewer.") &&
        Object.values(row.inputs ?? {}).some(
          (input) =>
            input === modelRef ||
            (row.op?.startsWith("measure.distance") &&
              typeof input === "string" &&
              input.startsWith(modelRef + "::")),
        ),
    );
  // Follow is a per-revision, per-tab choice. Observe each signed request only
  // once so a blocked move cannot surprise the user after a dialog closes.
  useEffect(() => {
    setFollowingCamera(false);
  }, [modelRef, activeVersion?.hash, snapshot?.inst, snapshot?.ai.active]);
  useEffect(() => {
    const item = snapshot?.focus;
    if (!item || seenCallout.current === item.id) return;
    seenCallout.current = item.id;
    const view = stage.current;
    if (
      !followingCamera ||
      !linked ||
      !view ||
      document.hidden ||
      !snapshot?.ai.active ||
      item.model !== current?.name ||
      item.v !== v ||
      item.hash !== index?.hash ||
      item.expires * 1000 <= Date.now() ||
      item.result ||
      dirty ||
      savingNote ||
      play ||
      tool !== "select" ||
      flags.section ||
      explode ||
      hidden.size ||
      pointers.current.size ||
      document.querySelector("dialog[open]") ||
      document.activeElement?.matches("textarea, input:not([type=checkbox]), select") ||
      Object.keys({ ...pose, ...item.pose }).some((name) => pose[name] !== item.pose[name])
    )
      return;
    if (item.view) {
      view.restoreCamera(item.view.camera);
      setOrtho(item.view.camera.ortho);
    } else if (item.ref && view.focusFace(item.ref)) {
      return;
    } else if (validPoint(item.at_mm)) view.flyTo(item.at_mm, item.ref);
  }, [snapshot?.focus?.id]);
  const refresh = async () => {
    const id = ++latestState.current;
    const state = await api<Snapshot>("state");
    if (id !== latestState.current) return;
    if (state.problem) setError(state.problem);
    if (pointers.current.size) {
      pendingState.current = true;
      return;
    }
    revision.current = Math.max(revision.current, state.selection.rev);
    const pin = editing.current;
    if (pin && state.models.find((m) => m.name === pin.model)?.versions.at(-1)?.v !== pin.v)
      setTarget((old) => (old && "model" in old && !old.v ? pin : old));
    setSnapshot(state);
  };
  function openGallery() {
    setPlay(undefined);
    setGallery(current);
  }

  function choose(next: Target) {
    if (!beforeLeave()) return false;
    stopReading();
    pendingFocus.current = null;
    setFailedUpdate(undefined);
    activity.dismiss();
    if ((target && !index && !work) || ("file" in next && target && "file" in target && next.file === target.file))
      setReload((n) => n + 1);
    setError("");
    setTarget(next);
    setTab("Details");
    if (innerWidth <= 1100) setLeft(false);
    return true;
  }
  useEffect(() => {
    const narrow = matchMedia("(max-width:1100px)");
    const hide = () => {
      // Collapsing the parent would discard a pending review in its native
      // dialog or a portalled Running viewers dialog.
      if (narrow.matches && !document.querySelector(".browser dialog[open], .viewer-sessions[open]"))
        setLeft(false);
    };
    narrow.addEventListener("change", hide);
    return () => narrow.removeEventListener("change", hide);
  }, []);
  useEffect(() => {
    inspector.current?.scrollTo(0, 0);
  }, [tab, sourceKey]);
  useEffect(() => {
    const cancel = new AbortController();
    // Redeem the one-time launch link even if this device cannot create a 3D context.
    // The next render can reuse the tab session after graphics have been enabled.
    const startup = connect();
    try {
      const view = new Stage(canvas.current!, cube.current!);
      stage.current = view;
      view.onBounds = (bounds, approximate) => setDimensions({ bounds, approximate });
      view.onHover = (name) => setHover(name ?? "");
      view.onOutside = setOutside;
    } catch {
      setGraphicsUnavailable(true);
      void startup.catch((e) => setError(human(e))).finally(() => setBusy(""));
      return () => cancel.abort();
    }
    const heartbeat = setInterval(() => api("alive", {}).catch(() => setOnline(false)), 240000);
    startup
      .then((initial) => {
        if (cancel.signal.aborted) return;
        setSnapshot(initial);
        if (initial.problem) setError(initial.problem);
        const focus = () => void api("focus", {}).catch(() => {});
        window.addEventListener("focus", focus, { signal: cancel.signal });
        if (initial.home) {
          setProjects(true);
          setLeft(false);
          setRight(false);
        }
        void api<Prefs>("prefs", undefined, cancel.signal)
          .then(setPrefs)
          .catch(() => {});
        revision.current = initial.selection.rev;
        setBusy("");
        const model = mainModel(initial.models);
        if (model) setTarget({ model: model.name });
        else if (initial.files.length === 1)
          setTarget({
            file: initial.files[0].path,
            name: initial.files[0].path,
          });
        else if (initial.files.length) setLeft(true);
        void watch(initial, cancel.signal, refresh, setOnline, activity.event).catch((e) => {
          if (cancel.signal.aborted) return;
          clearInterval(heartbeat);
          setPlay(undefined);
          setDisconnected(true);
          setError(human(e));
        });
      })
      .catch((e) => {
        setError(human(e));
        setBusy("");
      });
    return () => {
      cancel.abort();
      uploadRequest.current?.abort();
      clearInterval(heartbeat);
      stage.current?.dispose();
    };
  }, []);
  useEffect(() => {
    // Avoid swapping the mesh in the middle of a drag or a face click.
    const down = (e: PointerEvent) => pointers.current.add(e.pointerId);
    const up = (e?: PointerEvent) => {
      if (e) pointers.current.delete(e.pointerId);
      else pointers.current.clear();
      if (!pointers.current.size && pendingState.current) {
        pendingState.current = false;
        void refresh().catch((e) => setError(human(e)));
      }
    };
    const blur = () => up();
    window.addEventListener("pointerdown", down, true);
    window.addEventListener("pointerup", up, true);
    window.addEventListener("pointercancel", up, true);
    window.addEventListener("blur", blur);
    return () => {
      window.removeEventListener("pointerdown", down, true);
      window.removeEventListener("pointerup", up, true);
      window.removeEventListener("pointercancel", up, true);
      window.removeEventListener("blur", blur);
    };
  }, []);
  useEffect(() => {
    const changed = () => setSystemDark(systemTheme.matches);
    systemTheme.addEventListener("change", changed);
    return () => systemTheme.removeEventListener("change", changed);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
  }, [dark]);
  useEffect(() => {
    if (stage.current) {
      stage.current.shortcuts = prefs.shortcuts;
      stage.current.mouse = prefs.mouse ?? "orbit";
    }
  }, [prefs.shortcuts, prefs.mouse]);
  function mouseSetting(mouse: MousePreset) {
    setPrefs((old) => ({ ...old, mouse }));
    if (snapshot && !snapshot.folder.file) void api("prefs", { mouse }).catch((e) => setError(human(e)));
  }
  // Never save a thumbnail of a temporary upload or an isolated file preview.
  const canPreview = !!(
    snapshot?.projectsEnabled &&
    !snapshot.home &&
    !snapshot.folder.file &&
    (current || generation)
  );
  useEffect(() => {
    if (!index || !canPreview) return;
    const timer = setTimeout(() => {
      const image = stage.current?.thumbnail();
      if (image) void api("thumbnail", { image }).catch(() => {});
    }, 350);
    return () => clearTimeout(timer);
  }, [index, canPreview]);
  useEffect(() => {
    if (snapshot && !busy && !target && snapshot.models.length) {
      const first = mainModel(snapshot.models);
      if (first) choose({ model: first.name });
    }
  }, [snapshot, target, busy]);
  // Trash can change in another tab. Never leave the deleted mesh or its actions active.
  useEffect(() => {
    if (!snapshot?.trash?.length) return;
    const archived = new Set(snapshot.trash.map((item) => item.name));
    for (const layer of reference.layers) {
      if (archived.has(layer.id.split("@")[0])) reference.remove(layer.id);
    }
    if (target && "model" in target && archived.has(target.model) && !dirty) {
      setTarget(null);
      setError("");
      setTab("Details");
      setLeft(true);
      if (innerWidth <= 830) setRight(false);
    }
  }, [snapshot, target, dirty]);
  useEffect(() => {
    overlayRequest.current?.abort();
    stage.current?.revisions.select(
      source && "model" in source && snapshot ? JSON.stringify([snapshot.inst, source.model]) : "",
    );
    const identity = JSON.stringify([source, generation, activeVersion?.hash]);
    let previewHash = pausedPreview.current?.source === identity ? pausedPreview.current.hash : undefined;
    pausedPreview.current = null;
    setRefining(!!previewHash);
    setLoading(undefined);
    setRecentChanges(undefined);
    setOverlay(undefined);
    setPickedFinding(undefined);
    if (!source || !stage.current) {
      setIndex(undefined);
      setPreviousDisplay(undefined);
      last.current = undefined;
      setSelection(undefined);
      setPlay(undefined);
      stage.current?.pins([]);
      if (target || snapshot) setBusy("");
      if (target) {
        setError(
          dirty
            ? "This revision is unavailable. Your draft is in Notes."
            : "This revision is unavailable. Select another model.",
        );
        if (dirty) {
          setRight(true);
          setTab("Notes");
        }
      }
      return;
    }
    const ctrl = new AbortController();
    const view = stage.current,
      name = title(target) ?? "";
    const previous = current && last.current?.model === current.name ? last.current : undefined;
    // A failed live replacement pins the exact geometry still on the GPU. Do
    // not fetch the old revision again or attach the new identity to it.
    if (previous && failedUpdate && previous.v === v && previous.index.hash === activeVersion?.hash) return;
    setFailedUpdate(undefined);
    if (!previous) last.current = undefined;
    const previousPose = previous ? pose : {};
    setPreviousDisplay(previous?.v);
    setBusy(
      previous
        ? `Showing v${previous.v} while preparing v${v}`
        : previewHash
          ? "Preview · Loading detail"
          : "Preparing " + name,
    );
    if (!previous) setDimensions(undefined);
    setError(snapshot?.problem ?? "");
    setPlay(undefined);
    if (!previous) setPose({});
    if (!previous) {
      setFilter("face");
      setHidden(new Set());
      setExplode(0);
    }
    setIndex(undefined);
    setSelectionReminder(
      previous && previous.v !== v && (selection || pickedFinding)
        ? `Your pick belongs to v${previous.v}. Select it again to share a location on v${v}.`
        : "",
    );
    if (!previous) setSelection(undefined);
    setMeasuredFaces([]);
    setPoints([]);
    setHover("");
    if (!editing.current) {
      setDraft("");
      setDraftAt(undefined);
    }
    setTool("select");
    view.mark([]);
    view.hover();
    if (!previous) view.select();
    let replaced = false;
    const started = performance.now();
    const finishEarly = (error?: string) => {
      if (ctrl.signal.aborted) return;
      ctrl.abort();
      setLoading(undefined);
      setPreviousDisplay(undefined);
      setSelectionReminder("");
      setBusy("");
      pendingNote.current = null;
      pendingFocus.current = null;
      if (
        !replaced &&
        previous &&
        target &&
        v &&
        current?.versions.some((r) => r.v === previous.v && r.hash === previous.index.hash)
      ) {
        // The renderer still holds this exact revision. Pin it before re-enabling actions.
        setTarget({ model: previous.model, v: previous.v });
        setIndex(previous.index);
        setFailedUpdate({ requested: target, v });
        setError(
          error
            ? `Could not display v${v}. Still showing v${previous.v}. ${error}`
            : `Cancelled loading v${v}. Still showing v${previous.v}.`,
        );
      } else {
        last.current = undefined;
        setIndex(undefined);
        if (!replaced && previewHash && !error) {
          pausedPreview.current = { source: identity, hash: previewHash };
          setRefining(true);
        } else {
          setRefining(false);
          setError(error ?? "Loading cancelled.");
        }
      }
    };
    const stop = () => finishEarly();
    const phase = (label: string, transfer?: Transfer) => {
      if (!ctrl.signal.aborted) setLoading({ started, stop, phase: label, transfer });
    };
    const receive = (progress: Transfer) => phase("Receiving geometry", progress);
    phase("Building local display");
    const ready = async () => {
      if (pointers.current.size) phase("Release the pointer to finish");
      while (pointers.current.size && !ctrl.signal.aborted)
        await new Promise<void>((resume) => requestAnimationFrame(() => resume()));
      return !ctrl.signal.aborted;
    };
    loadView(source, ctrl.signal, !previous && !previewHash, receive, view.revisions.get)
      .then(async (data) => {
        if (ctrl.signal.aborted) return;
        if (activeVersion && activeVersion.hash !== data.index.hash)
          throw Error("Workspace and display versions differ. Reload the model.");
        if (data.index.tess.preview) {
          // Allow camera movement on the coarse mesh, but keep the inspector,
          // picks and downloads unavailable until the matching display arrives.
          phase("Opening preview");
          await view.load(data.index, data.glb, false, ready);
          if (ctrl.signal.aborted) return;
          previewHash = data.index.hash;
          setRefining(true);
          setBusy("Preview · Loading detail");
          phase("Building detailed geometry");
          data = await loadView(source, ctrl.signal, false, receive, view.revisions.get);
          if (ctrl.signal.aborted) return;
        }
        if (previewHash && data.index.hash !== previewHash)
          throw Error("The model changed during preview. Reload it to continue.");
        phase("Opening geometry");
        await view.load(data.index, data.glb, !!previous || !!previewHash, async () => {
          if (!(await ready())) return false;
          replaced = true;
          return true;
        });
        if (!ctrl.signal.aborted) {
          setLoading(undefined);
          setRefining(false);
          last.current = current && v ? { model: current.name, v, index: data.index } : undefined;
          setSelection(undefined);
          setPreviousDisplay(undefined);
          if (previous) {
            const names = new Set(records<{ name: string }>(data.index.parts).map((part) => part.name));
            const kept = new Set([...hidden].filter((part) => names.has(part)));
            setHidden(kept.size === names.size ? new Set() : kept);
            if (!names.size) setExplode(0);
            if (
              (filter === "part" && !names.size) ||
              (filter === "edge" && !data.index.edges.rows.length) ||
              (filter === "vertex" && !data.index.vertices.rows.length)
            )
              setFilter("face");
          }
          const nextJoints = records<Joint>(data.index.joints);
          if (
            previous &&
            current &&
            target &&
            "model" in target &&
            !target.v &&
            activeVersion &&
            previous.v < activeVersion.v &&
            ["mesh", "brep"].includes(data.index.kind) &&
            ["mesh", "brep"].includes(previous.index.kind)
          ) {
            const before = current.versions.find(
              (row) => row.v === previous.v && row.hash === previous.index.hash,
            );
            if (before) setRecentChanges({ model: current.name, before, after: activeVersion });
          }
          if (
            Object.entries(previousPose).every(([name, value]) =>
              nextJoints.some(
                (j) =>
                  j.name === name &&
                  !j.driver &&
                  j.kind !== "fixed" &&
                  (!j.range || (j.range[0] <= value && j.range[1] >= value)),
              ),
            )
          )
            setPose(previousPose);
          else setPose({});
          setIndex(data.index);
          setBusy("");
          const note = pendingNote.current;
          if (note && note.model === current?.name && note.v === v) displayNote(note);
          pendingNote.current = null;
          const callout = pendingFocus.current;
          pendingFocus.current = null;
          if (callout && callout.model === current?.name && callout.v === v && callout.hash === data.index.hash)
            displayFocus(callout);
        }
      })
      .catch((e) => finishEarly(human(e)));
    return () => {
      ctrl.abort();
      overlayRequest.current?.abort();
    };
  }, [sourceKey, activeVersion?.hash]);
  useEffect(() => {
    stage.current?.style(flags);
  }, [flags]);
  useEffect(() => {
    stage.current?.shade(shading);
  }, [shading]);
  useEffect(() => {
    stage.current?.appearance(appearance);
  }, [appearance]);
  useEffect(() => {
    if (!index) return;
    try {
      stage.current?.place(pose, explode, hidden);
    } catch (e) {
      setPlay(undefined);
      setError(human(e));
    }
  }, [index, pose, explode, hidden]);
  useEffect(() => {
    const j = joints.find((j) => j.name === play);
    if (!j || j.driver || j.kind === "fixed") return;
    const [lo, hi] = range(j, span);
    if (hi <= lo) return;
    const speed = j.kind === "revolute" ? 45 : 20;
    const length = hi - lo;
    const at = Math.min(length, Math.max(0, (pose[j.name] ?? j.home) - lo));
    const start = performance.now();
    let frame = 0;
    const tick = (t: number) => {
      const travelled = at + (Math.max(0, t - start) * speed) / 1000;
      const offset =
        !j.range && j.kind === "revolute"
          ? travelled % length
          : length - Math.abs((travelled % (2 * length)) - length);
      setPose((p) => ({
        ...p,
        [j.name]: lo + offset,
      }));
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [play, joints, span]);
  const clear = () => {
    if (!beforeLeave()) return false;
    if (selection || pickedFinding) publish();
    setPickedFinding(undefined);
    setMeasuredFaces([]);
    setPoints([]);
    stage.current?.mark([]);
    setSelection(undefined);
    stage.current?.select();
    setDraft("");
    setTool("select");
    return true;
  };
  // Neither a pair of mesh picks nor a reported dimension has a position
  // in an exploded view. A single annotation can still follow its own part.
  const clearDistance = () => {
    setMeasuredFaces([]);
    setPoints([]);
    stage.current?.clearDistance();
  };
  const activate = (next: Tool) => {
    if (!clear()) return;
    setTool(next);
    if (next === "measure") {
      setPlay(undefined);
      setExplode(0);
    }
  };
  const identity = () => ({
    ...source,
    hash: index?.hash,
    pose,
    camera: stage.current?.cameraState(),
  });
  const publish = (
    hit?: Selection | { kind: "finding"; result: string; letter: string; code: string; ref?: string; at_mm?: Vec },
    atPose = pose,
  ) => {
    if (!linked) return;
    const payload = hit
      ? { ...identity(), pose: atPose, items: [{ ...hit, ref: hit.ref || null }] }
      : { active: false };
    writes.current = writes.current
      .then(async () => {
        const reply = await api<{ rev: number }>("selection", {
          ...payload,
          base_rev: revision.current,
        });
        revision.current = reply.rev;
      })
      .catch(async (e) => {
        setError(human(e));
        await refresh().catch(() => {});
      });
  };
  const pick = (hit?: Selection) => {
    if (!index || busy) return;
    setSelectionReminder("");
    setPlay(undefined);
    if (!hit) {
      clear();
      return;
    }
    if (!beforeLeave()) return;
    if (tool === "measure") {
      const next = points.length === 1 ? [points[0], hit.at_mm] : [hit.at_mm];
      const face = hit.kind === "face" ? hit.ref : "";
      setMeasuredFaces(points.length === 1 ? [measuredFaces[0], face] : [face]);
      setPoints(next);
      stage.current?.mark(next);
      setTab("Details");
      if (innerWidth > 830) setRight(true);
      return;
    }
    stage.current?.clearDistance();
    setSelection(hit);
    setPickedFinding(undefined);
    stage.current?.select(hit.ref);
    setTab(tool === "pin" ? "Notes" : "Details");
    if (innerWidth > 830 || tool === "pin") setRight(true);
    publish(hit);
  };
  useEffect(() => {
    if (stage.current) {
      stage.current.onPick = pick;
      stage.current.pickFilter = filter;
    }
  });
  const toggle = (k: "edges" | "grid" | "section" | "xray") => {
    if (k === "section") {
      setSectionStats(false);
      setFlags((f) => ({ ...f, section: !f.section, box: undefined }));
      return;
    }
    setFlags((f) => ({ ...f, [k]: !f[k] }));
  };
  function editBox() {
    setFocusMode(false);
    setPlay(undefined);
    setSectionStats(false);
    setRight(true);
    setTab("Details");
    if (innerWidth <= 830) setLeft(false);
    setFlags((f) => ({ ...f, section: true, box: f.box ?? initialBox }));
    setBoxRequest((n) => n + 1);
  }
  const project = () => setOrtho(stage.current?.projection() ?? false);
  function openViews() {
    if (!index || busy || !current || !v || !stage.current || activeVersion?.hash !== index.hash) return;
    setPlay(undefined);
    setViewCapture({
      model: current.name,
      v,
      hash: index.hash,
      pose,
      hidden: [...hidden],
      explode,
      flags,
      appearance: { ...appearance, ambient: shading },
      camera: stage.current.cameraState(),
    });
  }
  function openBookmark(view: BookmarkView) {
    return showFocus({
      id: view.id,
      model: view.model,
      v: view.v,
      hash: view.hash,
      pose: view.pose,
      view,
      text: "",
      expires: Infinity,
    });
  }
  function toggleFocus() {
    setFocusMode((old) => !old);
    requestAnimationFrame(() => canvas.current?.focus({ preventScroll: true }));
  }
  function fitSelection() {
    if (!selection || !stage.current) return;
    setPlay(undefined);
    if (!stage.current.fitSelection(selection)) setError("Show the selected part first.");
    else canvas.current?.focus({ preventScroll: true });
  }
  // The animation loop can update a joint every frame. Read the current capture
  // from the shortcut without rebuilding the key listener on each frame.
  const viewsShortcut = useRef(openViews);
  viewsShortcut.current = openViews;
  useEffect(() => {
    // Keep an exit path when a project is removed externally during focused viewing.
    if (!target || (!busy && !index)) setFocusMode(false);
  }, [target, index, busy]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing) return;
      // An anchored picker sends keys from the option itself. Let it handle
      // type-ahead and Escape. Browser undo can otherwise change the previous
      // input and steal focus, even while a dialog's list is open.
      if (e.target instanceof Element && e.target.closest("option, optgroup")) {
        if ((e.ctrlKey || e.metaKey) && !e.altKey && /^[zy]$/i.test(e.key)) e.preventDefault();
        return;
      }
      if (document.querySelector("dialog[open]")) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && !e.altKey) {
        e.preventDefault();
        setPlay(undefined);
        setPalette(true);
        return;
      }
      if (e.key === "Escape") {
        if (focusMode) {
          toggleFocus();
          return;
        }
        clear();
        if (innerWidth <= 830) {
          setRight(false);
          setLeft(false);
        }
        return;
      }
      if (
        !prefs.shortcuts ||
        e.ctrlKey ||
        e.altKey ||
        e.metaKey ||
        !index ||
        /INPUT|TEXTAREA|SELECT/.test((e.target as Element).tagName)
      )
        return;
      switch (e.key.toLowerCase()) {
        case "/":
          e.preventDefault();
          setPlay(undefined);
          setPalette(true);
          break;
        case ".":
          fitSelection();
          break;
        case "z":
          toggleFocus();
          break;
        case "v":
          viewsShortcut.current();
          break;
        case "m":
          activate("measure");
          break;
        case "p":
          if (linked) activate("pin");
          break;
        case "s":
          toggle("section");
          break;
        case "e":
          toggle("edges");
          break;
        case "g":
          toggle("grid");
          break;
        case "x":
          toggle("xray");
          break;
        case "5":
          project();
          break;
        case "f":
          stage.current?.view("fit");
          break;
      }
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [index, linked, selection, prefs.shortcuts, dirty, focusMode]);
  async function sample() {
    setError("");
    setBusy("Building the sample gearbox");
    try {
      const target = await api<{ model: string }>("project", { sample: true });
      await refresh();
      choose({ model: target.model });
    } catch (e) {
      setError(human(e));
    } finally {
      setBusy("");
    }
  }
  function stopReading() {
    uploadRequest.current?.abort();
    uploadRequest.current = null;
    setReading(undefined);
  }
  async function localFile(input?: File) {
    if (!input || !beforeLeave()) return;
    activity.dismiss();
    setError("");
    uploadRequest.current?.abort();
    const ctrl = new AbortController();
    uploadRequest.current = ctrl;
    setReading({ label: "Reading " + input.name + " (" + bytes(input.size) + ")", started: performance.now() });
    try {
      const preview = await upload(input, ctrl.signal);
      if (ctrl.signal.aborted) return;
      setTarget(preview);
      setTab("Details");
      if (snapshot?.home || innerWidth <= 1100) setLeft(false);
      if (innerWidth > 830) setRight(true);
    } catch (e) {
      if (!ctrl.signal.aborted) setError(human(e));
    } finally {
      if (uploadRequest.current === ctrl) {
        uploadRequest.current = null;
        setReading(undefined);
      }
    }
  }
  function compose(note: Note, mode: "edit" | "comment") {
    if (!snapshot || !beforeLeave()) return;
    setConfirm(undefined);
    setEditText(mode === "edit" ? note.text : "");
    setEditNote({ original: note, revision: snapshot.notes.rev, mode });
    inspector.current?.scrollTo(0, 0);
  }
  async function changeNote(action: string, note?: Note) {
    if (savingNote || !snapshot?.folder.writable) return;
    const writing = action === "edit" || action === "comment";
    if (writing && (editConflict || editNote?.mode !== action || note?.id !== editNote.original.id)) return;
    if (action === "add" && (!draftAt || !draftAvailable)) return;
    setSavingNote(true);
    try {
      const fields = note
        ? { id: note.id, text: writing ? editText.trim() : undefined }
        : {
            model: draftAt!.model,
            v: draftAt!.v,
            hash: draftAt!.hash,
            pose: draftAt!.pose,
            camera: draftAt!.camera,
            ref: draftAt!.pick.ref || null,
            at_mm: draftAt!.pick.at_mm,
            normal: draftAt!.pick.normal,
            text: draft.trim(),
          };
      // Only rebase unrelated changes when the edited record still matches
      // the original. The worker checks this snapshot's revision atomically.
      const response = await api<{ undo?: { token: string; no: number; expires: number } }>("notes", {
        action,
        base_rev: snapshot.notes.rev,
        ...fields,
      });
      if (action === "delete" && response.undo) {
        const undo = response.undo;
        setDeletedNotes((old) => [...old.filter((row) => row.expires * 1000 > Date.now()).slice(-19), undo]);
        inspector.current?.scrollTo(0, 0);
      }
      if (!note) {
        setDraft("");
        setDraftAt(undefined);
        setTool("select");
      }
      setConfirm(undefined);
      if (writing) {
        setEditNote(undefined);
        setEditText("");
      }
      await refresh();
    } catch (e) {
      setError(human(e));
      await refresh().catch(() => {});
    } finally {
      setSavingNote(false);
    }
  }
  async function undoDelete() {
    if (!lastDeleted || savingNote || !snapshot?.folder.writable) return;
    setSavingNote(true);
    try {
      await api("notes", { action: "undo-delete", token: lastDeleted.token, base_rev: snapshot.notes.rev });
      setDeletedNotes((old) => old.filter((n) => n.token !== lastDeleted.token && n.expires * 1000 > Date.now()));
      setError("");
      await refresh();
    } catch (e) {
      setError(human(e));
      await refresh().catch(() => {});
    } finally {
      setSavingNote(false);
    }
  }
  function showNote(note: Note) {
    if (!note.verified) return;
    if (note.model !== current?.name || v !== note.v) {
      if (dirty && !beforeLeave()) return;
      pendingNote.current = note;
      setTarget({ model: note.model, v: note.v });
      setTab("Notes");
      setRight(true);
      return;
    }
    displayNote(note);
  }
  function displayNote(note: Note) {
    if (!clear()) return;
    setTab("Notes");
    setRight(true);
    if (innerWidth <= 1100) setLeft(false);
    setSelection(undefined);
    setPoints([]);
    setTool("select");
    setPlay(undefined);
    setPose(note.pose);
    setExplode(0);
    setHidden(new Set());
    stage.current?.select(note.ref);
    stage.current?.mark(validPoint(note.at_mm) ? [note.at_mm] : [], [note.ref]);
    requestAnimationFrame(() =>
      validPoint(note.at_mm) ? stage.current?.flyTo(note.at_mm, note.ref) : stage.current?.view("fit"),
    );
  }
  function showFocus(item: FocusItem) {
    const saved = snapshot?.models.find((m) => m.name === item.model)?.versions.find((r) => r.v === item.v);
    if (!saved || saved.hash !== item.hash || item.expires * 1000 <= Date.now())
      throw Error("The referenced revision is unavailable. Ask your AI to check the model again.");
    if (!beforeLeave()) return false;
    pendingNote.current = null;
    setPlay(undefined);
    if (item.model === current?.name && item.v === v && index?.hash === item.hash && !busy) {
      setTarget({ model: item.model, v: item.v });
      displayFocus(item);
    } else {
      pendingFocus.current = item;
      setTarget({ model: item.model, v: item.v });
      if (!index && !busy) setReload((n) => n + 1);
    }
    return true;
  }
  function displayFocus(item: FocusItem) {
    if (item.expires * 1000 <= Date.now()) return;
    if (!item.view) {
      setFocusMode(false);
      setRight(true);
      if (innerWidth <= 1100) setLeft(false);
    }
    setTab(item.result ? "Checks" : "Details");
    setTool("select");
    setSelection(undefined);
    setMeasuredFaces([]);
    setPoints([]);
    setPickedFinding(undefined);
    setPose(item.pose);
    setHidden(new Set(item.view?.hidden ?? []));
    setExplode(item.view?.explode ?? 0);
    if (item.dimension) {
      setFlags((f) => ({ ...f, section: false }));
      setSectionStats(false);
    }
    if (item.view) {
      setFlags(item.view.flags);
      const { ambient, ...surface } = item.view.appearance ?? { ...originalAppearance, ambient: false };
      setAppearance(surface);
      setShading(ambient);
      setSectionStats(false);
      setOrtho(item.view.camera.ortho);
      setOverlay(undefined);
    }
    // Agent callouts are transient hints. Never publish them as human picks.
    if (item.result) void loadReport(item.result, true);
    requestAnimationFrame(() => {
      const view = stage.current;
      if (
        !view ||
        last.current?.model !== item.model ||
        last.current.v !== item.v ||
        last.current.index.hash !== item.hash
      )
        return;
      view.select(item.ref);
      if (item.dimension) {
        view.showDistance(item.dimension.a_mm, item.dimension.b_mm);
        return;
      }
      view.mark(validPoint(item.at_mm) ? [item.at_mm] : [], item.ref ? [item.ref] : []);
      if (item.view) {
        view.restoreCamera(item.view.camera);
        return;
      }
      if (item.ref && view.focusFace(item.ref)) return;
      if (validPoint(item.at_mm)) view.flyTo(item.at_mm, item.ref);
      else view.view("fit");
    });
  }
  function replayDistance(report: Overlay) {
    const measured = report.dimension;
    if (!measured || !index || report.model !== modelRef || !beforeLeave()) return;
    const hash = index.hash;
    setPlay(undefined);
    setPose(report.pose || {});
    setExplode(0);
    setHidden(new Set());
    setFlags((f) => ({ ...f, section: false }));
    setSectionStats(false);
    setTool("select");
    setMeasuredFaces([]);
    setPoints([]);
    requestAnimationFrame(() => {
      if (last.current?.index.hash !== hash) return;
      stage.current?.showDistance(measured.a_mm, measured.b_mm);
    });
  }
  async function loadReport(id: string, fromCallout = false) {
    overlayRequest.current?.abort();
    const ctrl = new AbortController();
    overlayRequest.current = ctrl;
    try {
      const report = await api<Overlay>("overlay?result=" + encodeURIComponent(id), undefined, ctrl.signal);
      if (ctrl.signal.aborted) return;
      if (report.result !== id || (report.model && report.model !== modelRef))
        throw Error("This report belongs to a different revision.");
      if (!Array.isArray(report.findings) || !Array.isArray(report.checks))
        throw Error("This report is incomplete.");
      if (pickedFinding && !fromCallout) {
        publish();
        setPickedFinding(undefined);
      }
      setOverlay(report);
    } catch (e) {
      if (!ctrl.signal.aborted) setError(human(e));
    }
  }
  function showFinding(i: number) {
    const f = overlay?.findings[i];
    if (!overlay || !f || !clear()) return;
    setPlay(undefined);
    setPose(overlay.pose || {});
    setRight(true);
    if (innerWidth <= 1100) setLeft(false);
    setTab("Checks");
    const ref = f.ref?.split("::").at(-1);
    const letter = findingLetter(i);
    setPickedFinding(letter);
    publish(
      {
        kind: "finding",
        letter,
        code: f.code,
        result: overlay.result,
        ref,
        at_mm: validPoint(f.at) ? f.at : undefined,
      },
      overlay.pose || {},
    );
    stage.current?.select(ref);
    stage.current?.mark(validPoint(f.at) ? [f.at] : [], ref ? [ref] : []);
    requestAnimationFrame(() => {
      if (validPoint(f.at)) stage.current?.flyTo(f.at, ref);
      else if (ref) stage.current?.focusFace(ref);
    });
  }
  useEffect(() => {
    const view = stage.current;
    if (!view) return;
    const rows: Pin[] = [];
    const matches = (other?: Pose) =>
      joints.every(
        (j) =>
          j.driver ||
          j.kind === "fixed" ||
          Math.abs((other?.[j.name] ?? j.home) - (pose[j.name] ?? j.home)) < 1e-6,
      );
    if (index && showPins && !play && current) {
      for (const note of notes) {
        if (
          note.verified &&
          note.status !== "done" &&
          note.model === current.name &&
          note.v === v &&
          validPoint(note.at_mm) &&
          matches(note.pose)
        ) {
          rows.push({
            kind: "note",
            id: "note:" + note.id,
            label: String(note.no),
            at_mm: note.at_mm,
            ref: note.ref,
            title: note.text.slice(0, 100),
          });
        }
      }
      if (overlay && matches(overlay.pose))
        overlay.findings.forEach((f, i) => {
          if (validPoint(f.at))
            rows.push({
              kind: "finding",
              id: "finding:" + i,
              label: findingLetter(i),
              title: f.code,
              severity: f.sev,
              ref: f.ref?.split("::").at(-1),
              at_mm: f.at,
            });
        });
    }
    view.pins(rows);
  }, [index, showPins, play, current, v, notes, overlay, pose, joints]);
  useEffect(() => {
    if (stage.current)
      stage.current.onPin = (pin) => {
        if (pin.kind === "note") {
          const note = notes.find((n) => "note:" + n.id === pin.id);
          if (note) showNote(note);
        } else showFinding(Number(pin.id.slice("finding:".length)));
      };
  });
  async function takeFolder() {
    if (snapshot?.ai.busy.length && !moveAI) {
      setMoveAI(true);
      return;
    }
    try {
      await api("ai-folder", { move: moveAI });
      setMoveAI(false);
      await refresh();
    } catch (e) {
      setError(human(e));
      setMoveAI(false);
      await refresh().catch(() => {});
    }
  }
  function copy(text: string) {
    navigator.clipboard
      .writeText(text)
      .then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      })
      .catch(() => setError("Clipboard access is unavailable. Select the text to copy it."));
  }
  const measurement = points.length === 2 ? fmt(dist(points[0], points[1])) + " mm" : "";
  const tip =
    tool === "measure"
      ? measurement || "Pick " + (points.length ? "the second" : "the first") + " point"
      : tool === "pin"
        ? "Select a face to annotate"
        : hover
          ? hover
          : prefs.mouse === "pan"
            ? "Drag to pan · Right-drag to orbit · Scroll to zoom"
            : prefs.mouse === "middle"
              ? "Middle-drag to orbit · Right-drag to pan · Scroll to zoom"
              : "Drag to orbit · Scroll to zoom · Right-drag to pan";
  const selectedRef = selection?.ref && (linked ? modelRef + "::" : "") + selection.ref;
  const versions = current?.versions ?? [];
  const versionPos = versions.findIndex((row) => row.v === v);
  const revisionLabel = (row: Saved["versions"][number]) =>
    ("v" + row.v + " " + (row.op?.split("@")[0] ?? "")).trim();
  const visible = !!index && !busy;
  const printable = visible && !!source && ["mesh", "brep", "asm", "surface"].includes(index.kind);
  const canPrepare = printable && linked && !!source && "model" in source;
  const canMap = !!index && (["mesh", "brep"].includes(index.kind) || !!index.plate);
  const canDraft = canMap && !index.plate && !index.tess.preview && !index.tess.decimated;
  function showMap(mode: Mapped["mode"]) {
    setFocusMode(false);
    setPlay(undefined);
    setTab("Details");
    setRight(true);
    if (innerWidth <= 830) setLeft(false);
    setMapRequest({ mode });
  }
  function commandList(): Command[] {
    const commands: Command[] = [];
    function add(label: string, run: () => void, group = "View", shortcut?: string, words?: string) {
      commands.push({ label, run, group, shortcut, words });
    }
    if (visible) {
      if (canMap) {
        add("Wall thickness map", () => showMap("thickness"), "Inspect", undefined, "thin walls samples");
        add("Layer overhang map", () => showMap("overhang"), "Inspect", undefined, "FDM printability supports");
        if (canDraft)
          add("Draft angle map", () => showMap("draft"), "Inspect", undefined, "pull angle mold mould ejection");
      }
      add("Section box", editBox, "Inspect", undefined, "clip six planes cut limits");
      if (selection) add("Fit selection", fitSelection, "View", ".", "centre focus zoom selected face part");
      add("Fit model", () => stage.current?.view("fit"), "View", "F", "centre frame zoom all");
      add("Home view", () => stage.current?.view("iso"), "View", "0", "isometric");
      add(focusMode ? "Exit focus mode" : "Focus mode", toggleFocus, "View", "Z", "full screen");
      if (current) add("Saved views", openViews, "View", "V", "bookmark pose camera");
      if (current && versions.length > 1)
        add("Revision previews", openGallery, "Review", undefined, "history thumbnails gallery");
      add(ortho ? "Perspective projection" : "Orthographic projection", project, "View", "5");
      if (canPrepare)
        add(
          index?.plate ? "Edit print bed" : "Prepare print bed",
          () => prepareBed(),
          "Print",
          undefined,
          "arrange build plate lay flat rotate",
        );
      if (printable) {
        add("Export STL or 3MF", () => prepareFile("export"), "File", undefined, "download mesh");
        add(
          "Slice locally",
          () => prepareFile("slice"),
          "Print",
          undefined,
          "OrcaSlicer PrusaSlicer G-code printer layers",
        );
      }
      add(
        "Measure distance",
        () => {
          setFocusMode(false);
          activate("measure");
        },
        "Inspect",
        "M",
        "ruler",
      );
      for (const [key, name, shortcut] of [
        ["section", "Section cut", "S"],
        ["edges", "Edges", "E"],
        ["grid", "Grid", "G"],
        ["xray", "X-ray", "X"],
      ] as const) {
        add(
          (flags[key] ? "Hide " : "Show ") + name,
          () => {
            if (key === "section") setFocusMode(false);
            toggle(key);
          },
          "Inspect",
          shortcut,
        );
      }
      if (index && ["asm", "mesh", "brep", "surface"].includes(index.kind)) {
        add(
          (shading ? "Hide" : "Show") + " ambient occlusion",
          () => setShading(!shading),
          "Inspect",
          undefined,
          "shade recesses shadows lighting",
        );
        for (const mode of ["cad", "studio", "zebra"] as const) {
          add(
            appearances[mode],
            () => setAppearance((current) => ({ ...current, mode })),
            "Inspect",
            undefined,
            "surface appearance reflection lighting",
          );
        }
      }
      if (linked)
        add(
          "Pin note",
          () => {
            setFocusMode(false);
            activate("pin");
          },
          "Review",
          "P",
          "annotation",
        );
      for (const panel of ["Details", "Notes", "Checks"] as const) {
        add(
          "Open " + panel,
          () => {
            setFocusMode(false);
            setRight(true);
            setTab(panel);
            if (innerWidth <= 830) setLeft(false);
          },
          "Review",
        );
      }
      for (const direction of ["top", "front", "right", "back", "bottom", "left"]) {
        add(
          "Fit " + direction + " view",
          () => stage.current?.view(direction),
          "View",
          undefined,
          "orientation cube",
        );
      }
      if (parts.length)
        add("Show all parts", () => setHidden(new Set()), "View", undefined, "visibility assembly");
      if (joints.length)
        add(
          "Reset assembly pose",
          () => {
            if (!clear()) return;
            setPlay(undefined);
            setPose({});
            setExplode(0);
          },
          "View",
        );
    }
    add("Open model file", () => file.current?.click(), "File", undefined, "import stl step 3mf obj");
    if (snapshot?.projectsEnabled)
      add(
        "Open projects",
        () => {
          setFocusMode(false);
          setProjects(true);
        },
        "File",
        undefined,
        "recent new project folder",
      );
    for (const m of snapshot?.models ?? []) {
      add(m.name, () => choose({ model: m.name }), "Model", undefined, "open latest " + m.kind);
      if (m.versions.length > 1)
        for (const version of m.versions.slice().reverse())
          add(
            m.name + "@v" + version.v,
            () => choose({ model: m.name, v: version.v }),
            "Revision",
            undefined,
            "open pin version " + version.v,
          );
    }
    if (visible && index) {
      const col = index.faces.cols.indexOf("name");
      for (const row of index.faces.rows) {
        const face = row[col];
        if (typeof face !== "string" || !face || hidden.has(face.split("/")[0])) continue;
        add(
          face,
          () => {
            setPlay(undefined);
            if (!stage.current?.focusFace(face)) setError("Face unavailable. Choose a visible face.");
          },
          "Face",
          undefined,
          "focus zoom " + modelRef,
        );
      }
    }
    return commands;
  }
  function prepareBed(selected?: string) {
    if (!canPrepare || !index || !source || !("model" in source) || !beforeLeave()) return;
    setPlay(undefined);
    setOutputRequest(undefined);
    setBedEditor({ source: { ...source, expected: index.hash }, index, selected });
  }
  function savedBed(saved: SavedPlate, destination: Destination, layout: Checked, printer?: string) {
    setBedEditor(undefined);
    activity.dismiss();
    const pinned = { model: saved.model, v: saved.v };
    setTarget(pinned);
    setTab("Details");
    setError("");
    if (innerWidth <= 1100) setLeft(false);
    void refresh().catch((e) => setError(human(e)));
    if (destination !== "show") {
      setOutputRequest({
        action: destination,
        printer,
        source: pinned,
        title: saved.model,
        expected: saved.hash,
        parts: Object.keys(layout.items),
        writable: true,
        pose: {},
        previewOnly: false,
        plate: { version: 1, bed_mm: layout.bed_mm, edge_mm: layout.edge_mm, gap_mm: layout.gap_mm },
      });
    }
  }
  function prepareFile(action: OutputRequest["action"]) {
    if (!index || !source || !target || !printable) return;
    setPlay(undefined);
    const names = parts.map((p) => p.name);
    const shown = names.filter((name) => !hidden.has(name));
    const picked = selection?.kind === "part" ? selection.ref?.split("/")[0] : undefined;
    setOutputRequest({
      action,
      writable: !!snapshot?.folder.writable && "model" in source,
      source,
      expected: index.hash,
      title: title(target)!,
      pose,
      parts: names,
      selected: index.plate
        ? undefined
        : picked && shown.includes(picked)
          ? picked
          : shown.length === 1
            ? shown[0]
            : undefined,
      plate: index.plate,
      previewOnly: !!explode || flags.section || reference.layers.length > 0,
    });
  }
  function changeModel(request: ChangeRequest) {
    if (!(request.action === "untrash" && request.name === archiveName) && !beforeLeave()) return;
    setPlay(undefined);
    setChangeRequest(request);
  }
  function changed(request: ChangeRequest, revision: number) {
    setChangeRequest(undefined);
    activity.dismiss();
    void refresh()
      .then(() => {
        if (request.action === "untrash" && request.name === archiveName) {
          setError("");
          setRight(true);
          setTab("Notes");
          if (draftAt) setTarget({ model: draftAt.model, v: draftAt.v });
          return;
        }
        if (request.action !== "trash") {
          setTarget({ model: request.name });
          setTab("Details");
          setError("");
          if (innerWidth <= 1100) setLeft(false);
        }
        if (request.action === "remove-part") {
          setSelectionReminder(`Removed ${request.part} in v${revision}. Restore v${request.v} to bring it back.`);
        }
      })
      .catch((e) => setError(human(e)));
  }
  const update = activity.update;
  useEffect(() => {
    // A failed load, a pinned older version and an unrelated save must not
    // clear the latest revision's marker. Check the installed display first.
    if (!current || !v || !visible || index.hash !== activeVersion?.hash) return;
    if (activity.unseen.get(current.name) === v) activity.reviewed(current.name, v);
  }, [activity.unseen, current?.name, v, visible, index?.hash, activeVersion?.hash]);
  useEffect(() => {
    for (const [model, version] of activity.unseen) {
      if (reference.layers.some((layer) => !layer.busy && !layer.hidden && layer.id === model + "@v" + version))
        activity.reviewed(model, version);
    }
  }, [reference.layers, activity.unseen]);
  const latestElsewhere =
    update && (current?.name !== update.model || v !== update.v || update.race)
      ? snapshot?.models.find(
          (m) => m.name === update.model && m.versions.at(-1)?.v === update.v && !isConstructionStep(m),
        )
      : undefined;
  const canAddUpdate =
    update &&
    visible &&
    current &&
    current.name !== update.model &&
    !update.race &&
    !reference.layers.some((layer) => layer.id === update.model + "@v" + update.v);
  const client = snapshot?.ai.sessions.find((s) => s.here)?.name;
  const read = activity.read(snapshot, modelRef, selection);
  const steps = snapshot?.models.filter(isConstructionStep) ?? [];
  const models = snapshot?.models.filter((m) => !isConstructionStep(m)) ?? [];
  const modelRow = (m: Saved) => {
    const pending = activity.unseen.get(m.name);
    const status =
      pending && pending === m.versions.at(-1)?.v ? (pending === 1 ? "New" : "Updated") : undefined;
    return (
      <div className="model-row" key={m.name}>
        <button
          className={"row" + (current?.name === m.name ? " chosen" : "")}
          onClick={() => choose({ model: m.name })}
          title={m.name}
          aria-description={status && status + " · v" + pending}
        >
          {m.kind === "asm" ? <Boxes /> : <Box />}
          <span>
            <b>{label(m.name)}</b>
            <small>
              {m.kind} · {m.versions.length} {m.versions.length === 1 ? "version" : "versions"}
              {status && (
                <strong className="unseen-revision" aria-hidden="true">
                  {status}
                </strong>
              )}
            </small>
          </span>
        </button>
        {snapshot?.folder.writable && (
          <RemoveButton
            label={"Delete model " + m.name}
            click={() => {
              const latest = m.versions.at(-1)!;
              changeModel({ action: "trash", name: m.name, v: latest.v, expected: latest.hash });
            }}
          />
        )}
      </div>
    );
  };
  if (graphicsUnavailable) {
    return (
      <section role="alert" className="graphics-unavailable">
        <h1>WebGL 2 is unavailable</h1>
        <p>
          Enable hardware acceleration and try again. You can also start the viewer in another browser with WebGL 2
          support.
        </p>
        {error && <p>{error}</p>}
        <button disabled={!!busy} onClick={retryGraphics}>
          Retry 3D view
        </button>
      </section>
    );
  }
  return (
    <main
      className={focusMode ? "focus-mode" : undefined}
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        void localFile(e.dataTransfer.files[0]);
      }}
    >
      <header>
        <span className="brand">
          <Box /> <b>CAD_For_AI</b>
        </span>
        <Button
          name="Project panel"
          icon={<PanelLeft />}
          click={() => {
            setLeft(!left);
            if (innerWidth <= 830) setRight(false);
          }}
          active={left}
        />
        {snapshot?.projectsEnabled ? (
          <Button
            name={snapshot.folder.name ? "Projects · " + snapshot.folder.name : "Projects"}
            icon={<FolderKanban />}
            click={() => {
              setPlay(undefined);
              setProjects(true);
            }}
          >
            <span className="folder" title={snapshot.folder.root}>
              {snapshot.folder.name}
            </span>
          </Button>
        ) : (
          <span className="folder" title={snapshot?.folder.root}>
            {snapshot?.folder.name || "Local workspace"}
          </span>
        )}
        <span className="current">{title(target)}</span>
        {current && <span className="tag">v{v}</span>}
        <span className="grow" />
        <span className={"connection" + (online ? " online" : "")}>
          <i />
          {online ? "Watching" : disconnected ? "Disconnected" : "Connecting"}
        </span>
        <input
          hidden
          ref={file}
          type="file"
          accept={webAccept}
          onChange={(e) => {
            void localFile(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
        <Button name="Open model" icon={<FolderOpen />} click={() => file.current?.click()}>
          <span className="optional">Open model</span>
        </Button>
        <Button name="Export" icon={<Download />} disabled={!printable} click={() => prepareFile("export")}>
          <span className="optional">Export</span>
        </Button>
        <Button name="Prepare print bed" icon={<LayoutGrid />} disabled={!canPrepare} click={() => prepareBed()}>
          <span className="optional">{index?.plate ? "Edit bed" : "Prepare"}</span>
        </Button>
        <Button name="Slice" icon={<Printer />} disabled={!printable} click={() => prepareFile("slice")}>
          <span className="optional">Slice</span>
        </Button>
        <Button
          name={dark ? "Light theme" : "Dark theme"}
          icon={dark ? <Sun /> : <Moon />}
          click={() => {
            const theme = dark ? "light" : "dark";
            setPrefs({ ...prefs, theme });
            if (snapshot?.projectsEnabled) void api("prefs", { theme }).catch((e) => setError(human(e)));
          }}
        />
        <Button
          name="Inspector"
          icon={<PanelRight />}
          active={right}
          click={() => {
            setRight(!right);
            if (innerWidth <= 1100) setLeft(false);
          }}
        />
      </header>
      {comparePair && (
        <SideBySide pair={comparePair} mouse={prefs.mouse ?? "orbit"} close={() => setComparePair(undefined)} />
      )}
      {palette && <Commands actions={commandList()} close={() => setPalette(false)} shortcuts={prefs.shortcuts} />}
      {viewCapture && (
        <SavedViews
          capture={viewCapture}
          writable={!!snapshot?.folder.writable}
          show={openBookmark}
          close={() => setViewCapture(undefined)}
        />
      )}
      {bedEditor && snapshot && (
        <PlateEditor
          start={bedEditor}
          models={snapshot.models}
          readOnly={!snapshot.folder.writable}
          dark={dark}
          close={() => setBedEditor(undefined)}
          saved={savedBed}
        />
      )}
      {outputRequest && (
        <OutputDialog
          request={outputRequest}
          close={() => setOutputRequest(undefined)}
          prepareBed={canPrepare && index?.hash === outputRequest.expected ? prepareBed : undefined}
        />
      )}
      {changeRequest && (
        <ChangeDialog request={changeRequest} close={() => setChangeRequest(undefined)} changed={changed} />
      )}
      {gallery && (
        <RevisionGallery
          initial={gallery}
          active={gallery.name === current?.name ? v : undefined}
          latest={snapshot?.models.find((row) => row.name === gallery.name)}
          close={() => setGallery(undefined)}
          pick={(revision) => choose({ model: gallery.name, v: revision.v })}
        />
      )}
      {projects && snapshot?.projectsEnabled && (
        <Projects
          close={() => setProjects(false)}
          openFile={() => {
            setProjects(false);
            file.current?.click();
          }}
          current={snapshot.folder.root}
          changed={setPrefs}
          beforeLeave={beforeLeave}
          sessions={snapshot.home || snapshot.folder.writable ? (
            <ViewerSessions stopped={stopped} protectDraft={dirty || savingNote} iconOnly />
          ) : null}
          welcome={snapshot.home}
          engine={snapshot.engine.version}
          drop={(item) => void localFile(item)}
        />
      )}
      <h1 className="sr-only">{title(target) || "Local viewer"} · CAD for AI</h1>
      <div className="work">
        {left && (
          <aside className="browser" aria-label="Project contents">
            <div className="panel-title">
              <h2>Project</h2> <Button name="Close project" icon={<X />} click={() => setLeft(false)} />
            </div>
            <h3>
              Models <small>{models.length}</small>
            </h3>
            {models.map(modelRow)}
            {steps.length > 0 && (
              <details className="model-trash construction-steps">
                <summary>Construction steps ({steps.length})</summary>
                <p>Intermediate shapes saved by the generator. Select one to inspect its history.</p>
                {steps.map(modelRow)}
              </details>
            )}
            {!!snapshot?.trash?.length && (
              <details className="model-trash">
                <summary>
                  <Trash2 /> Trash ({snapshot.trash.length})
                </summary>
                {snapshot.trash.map((row) => (
                  <div key={row.name} className="model-row">
                    <span>
                      {row.name} · v{row.v}
                    </span>
                    <button
                      className="subtle"
                      disabled={!snapshot.folder.writable}
                      aria-label={"Restore model " + row.name}
                      onClick={() =>
                        changeModel({ action: "untrash", name: row.name, v: row.v, expected: row.hash })
                      }
                    >
                      <RotateCcw /> Restore
                    </button>
                  </div>
                ))}
              </details>
            )}
            {!snapshot?.models.length && snapshot?.folder.writable ? (
              <StarterPrompts copy={copy} />
            ) : (
              !snapshot?.models.length && (
                <p>No saved models yet. Models your agent saves in this workspace will appear here.</p>
              )
            )}
            {snapshot?.folder.syncHint && (
              <p className="warning">This folder may be synced. Edit it on one device at a time.</p>
            )}
            {snapshot && visible && (
              <ReferenceLayers reference={reference} models={snapshot.models} current={modelRef} />
            )}
            {parts.length > 0 && (
              <>
                <h3>
                  Parts <small>{parts.length}</small>
                </h3>
                {parts.map((p) => (
                  <div className="part-row" key={p.name}>
                    <button
                      aria-pressed={!hidden.has(p.name)}
                      className="row"
                      onClick={() => {
                        const s = new Set(hidden);
                        if (s.has(p.name)) s.delete(p.name);
                        else s.add(p.name);
                        clearDistance();
                        setHidden(s);
                      }}
                    >
                      {hidden.has(p.name) ? <EyeOff /> : <Eye />}
                      {p.name}
                    </button>
                    <button
                      title={"Isolate " + p.name}
                      aria-label={"Isolate " + p.name}
                      onClick={() => {
                        clearDistance();
                        setHidden(new Set(parts.filter((row) => row.name !== p.name).map((row) => row.name)));
                      }}
                    >
                      Only
                    </button>
                    {linked && current && v && index && (
                      <RemoveButton
                        label={"Remove part " + p.name}
                        disabled={
                          v !== versions.at(-1)?.v
                            ? "Select the latest revision to remove a part."
                            : parts.length < 2
                              ? "Use Delete model to remove the last part."
                              : undefined
                        }
                        click={() =>
                          changeModel({
                            action: "remove-part",
                            name: current.name,
                            v,
                            expected: index.hash,
                            part: p.name,
                            joints: joints
                              .filter((j) => j.child === p.name || j.parent === p.name)
                              .map((j) => j.name),
                          })
                        }
                      />
                    )}
                  </div>
                ))}
                {hidden.size > 0 && (
                  <button className="subtle" onClick={() => setHidden(new Set())}>
                    <Eye />
                    Show all parts ({hidden.size} hidden)
                  </button>
                )}
                <label className="range">
                  Explode <output>{Math.round(explode * 100)}%</output>
                  <input
                    type="range"
                    min="0"
                    max="1"
                    step=".01"
                    value={explode}
                    aria-label="Explode"
                    onChange={(e) => {
                      clearDistance();
                      setExplode(+e.target.value);
                    }}
                  />
                </label>
              </>
            )}
            {snapshot?.files.length ? (
              <>
                <h3>Files</h3>
                {snapshot.files.map((row) => (
                  <button
                    key={row.path}
                    className="row"
                    onClick={() => choose({ file: row.path, name: row.path })}
                  >
                    <FileBox />
                    <span>{row.path}</span>
                  </button>
                ))}
              </>
            ) : null}
            <div className="grow" />
            {snapshot && !snapshot.home && (
              <>
                <h3>AI workspace</h3>
                <ConnectClient />
                {snapshot.folder.writable && <ViewerSessions stopped={stopped} protectDraft={dirty || savingNote} />}
                {linked && snapshot.ai.active && (
                  <label className="shade-control" title="Follow new camera requests for this revision and pose only">
                    <input
                      type="checkbox"
                      checked={followingCamera}
                      onChange={(e) => setFollowingCamera(e.target.checked)}
                    />
                    Follow AI camera
                  </label>
                )}
                {followingCamera && (
                  <p>Only new camera requests for the current revision and pose can move this view.</p>
                )}
                {!snapshot.folder.writable && (
                  <p>Settings preview only. Open a writable project to connect an AI.</p>
                )}
              </>
            )}
            {snapshot?.folder.writable && (
              <>
                {snapshot.ai.sessions.map((s, i) => (
                  <p key={i}>
                    {s.name} ·{" "}
                    {s.here ? (s.following ? "Following here" : "Pinned here") : "Working in " + s.folder}
                    {!s.here && (
                      <button
                        className="subtle"
                        onClick={() =>
                          copy("Work in the folder open in the CAD_For_AI viewer: " + snapshot.folder.root)
                        }
                      >
                        <Copy />
                        Copy folder prompt
                      </button>
                    )}
                  </p>
                ))}
                {snapshot.ai.active ? (
                  <p>{snapshot.ai.sessions.length ? "This project is active." : "Ready for a local AI client."}</p>
                ) : (
                  <>
                    {moveAI && (
                      <p>
                        {snapshot.ai.busy.map((s) => s.name + " in " + s.folder).join(", ")}. Move active work to
                        this project?
                      </p>
                    )}
                    <button className="subtle" onClick={takeFolder}>
                      {moveAI ? "Move here" : "Let the AI work here"}
                    </button>
                    {moveAI && <button onClick={() => setMoveAI(false)}>Cancel</button>}
                  </>
                )}
              </>
            )}
            {snapshot?.folder.root && (
              <button className="path" title="Copy workspace path" onClick={() => copy(snapshot.folder.root)}>
                <Copy />
                <span>{snapshot.folder.root}</span>
              </button>
            )}
          </aside>
        )}
        <section className="stage" aria-label="Model viewport" aria-busy={!!busy}>
          <canvas
            aria-label="3D model"
            ref={canvas}
            tabIndex={0}
            style={{
              visibility: visible || refining || (busy && previousDisplay) ? "visible" : "hidden",
              pointerEvents: visible || refining ? "auto" : "none",
            }}
          />
          <div className="orientation" hidden={!visible}>
            <div ref={cube} />
            <div className="float">
              <Button name="Home view" icon={<House />} click={() => stage.current?.view("iso")} />
              <Button name="Fit model" icon={<Maximize />} click={() => stage.current?.view("fit")} />
              <Button name="Orthographic projection" icon={<Cuboid />} active={ortho} click={project} />
            </div>
            <div className="float view-choices">
              <Button
                name="Command palette"
                icon={<Search />}
                click={() => {
                  setPlay(undefined);
                  setPalette(true);
                }}
              />
              {current && <Button name="Saved views" icon={<Bookmark />} click={openViews} />}
              <Button
                name={focusMode ? "Exit focus mode" : "Focus mode"}
                icon={focusMode ? <Shrink /> : <Expand />}
                active={focusMode}
                click={toggleFocus}
              />
            </div>
          </div>
          {visible && (
            <>
              <div className="toolbar float" role="toolbar" aria-label="Model tools">
                <Button
                  name="Select"
                  icon={<MousePointer2 />}
                  active={tool === "select"}
                  click={() => activate("select")}
                />
                <Button
                  name={shortcut("Measure", "M")}
                  icon={<Ruler />}
                  active={tool === "measure"}
                  click={() => activate(tool === "measure" ? "select" : "measure")}
                />
                <Button
                  name={shortcut("Section", "S")}
                  icon={<Scissors />}
                  active={flags.section}
                  click={() => toggle("section")}
                />
                <Button
                  name={shortcut("Pin note", "P")}
                  disabled={!linked}
                  icon={<PenLine />}
                  active={tool === "pin"}
                  click={() => activate(tool === "pin" ? "select" : "pin")}
                />
                <span className="separator" />
                <Button
                  name={shortcut("X-ray", "X")}
                  icon={<ScanLine />}
                  active={flags.xray}
                  click={() => toggle("xray")}
                />
                <Button
                  name={shortcut("Edges", "E")}
                  icon={<Layers />}
                  active={flags.edges}
                  click={() => toggle("edges")}
                />
                <Button
                  name={shortcut("Grid", "G")}
                  icon={<Grid3X3 />}
                  active={flags.grid}
                  click={() => toggle("grid")}
                />
                <Button
                  name="Checks"
                  icon={<CircleAlert />}
                  click={() => {
                    setRight(true);
                    setTab("Checks");
                  }}
                />
              </div>
              {flags.section && (
                <div className="cut float">
                  <select
                    aria-label="Section axis"
                    value={flags.box ? "box" : flags.axis}
                    onChange={(e) => {
                      if (e.target.value === "box") editBox();
                      else setFlags({ ...flags, box: undefined, axis: e.target.value as "x" | "y" | "z" });
                    }}
                  >
                    <option value="x">X</option>
                    <option value="y">Y</option>
                    <option value="z">Z</option>
                    <option value="box">Box</option>
                  </select>
                  {flags.box ? (
                    <>
                      <button className="adjust-limits" onClick={editBox}>Adjust limits</button>
                      <button className="reset-box" onClick={() => setFlags({ ...flags, box: initialBox })}>Reset box</button>
                    </>
                  ) : (
                    <>
                      <input
                        type="range"
                        aria-label="Section position"
                        min="0"
                        max="1"
                        step=".005"
                        value={flags.level}
                        onChange={(e) => setFlags({ ...flags, level: +e.target.value })}
                      />
                      <button onClick={() => setFlags({ ...flags, flip: !flags.flip })}>Flip</button>
                      {index && ["mesh", "brep", "asm"].includes(index.kind) && (
                        <button
                          aria-pressed={sectionStats}
                          className={sectionStats ? "active" : ""}
                          onClick={() => {
                            setSectionStats(!sectionStats);
                            setRight(true);
                            setTab("Details");
                            setPlay(undefined);
                            setExplode(0);
                            inspector.current?.scrollTo(0, 0);
                          }}
                        >
                          Analyze
                        </button>
                      )}
                    </>
                  )}
                  <Button name="Close section" icon={<X />} click={() => toggle("section")} />
                </div>
              )}
              {tool === "measure" && <output className="reading float">{tip}</output>}
              {current && versions.length > 1 && (
                <div className="timeline float">
                  <Button name="Revision previews" icon={<Images />} click={openGallery} />
                  <Button
                    name="Previous revision"
                    disabled={versionPos <= 0}
                    icon={<ChevronLeft />}
                    click={() =>
                      choose({
                        model: current.name,
                        v: versions[versionPos - 1].v,
                      })
                    }
                  />
                  <span className="revision-picker">
                    <select
                      aria-label="Model revision"
                      title={activeVersion && revisionLabel(activeVersion)}
                      value={v}
                      onChange={(e) => choose({ model: current.name, v: +e.target.value })}
                    >
                      {versions.map((r) => (
                        <option key={r.v} value={r.v}>
                          {revisionLabel(r)}
                        </option>
                      ))}
                    </select>
                    <ChevronDown aria-hidden="true" size={13} />
                  </span>
                  <Button
                    name="Next revision"
                    disabled={versionPos >= versions.length - 1}
                    icon={<ChevronRight />}
                    click={() =>
                      choose({
                        model: current.name,
                        v: versions[versionPos + 1].v,
                      })
                    }
                  />
                  {target && "model" in target && target.v && (
                    <button className="follow-latest" onClick={() => choose({ model: current.name })}>
                      Follow latest
                    </button>
                  )}
                </div>
              )}
            </>
          )}
          {busy ? (
            <div className={"loading float" + (refining && !reading ? " refining" : "")}>
              <Progress
                title={busy + "…"}
                started={reading?.started ?? loading?.started}
                phase={reading ? "Copying to local preview" : loading?.phase}
                transfer={reading ? undefined : loading?.transfer}
              />
              {reading ? (
                <button onClick={stopReading}>Cancel import</button>
              ) : loading && (
                <button onClick={loading.stop}>Cancel loading</button>
              )}
            </div>
          ) : refining ? (
            <div className="loading float refining">
              <div className="job-progress" role="status">Preview only. Load detail to select or export.</div>
              <button onClick={() => setReload((n) => n + 1)}>Load detail</button>
            </div>
          ) : (
            !index && (
              <div className="empty">
                <span className="big-icon">
                  <Boxes />
                </span>
                <h2>Inspect a model</h2>
                <p>
                  {snapshot?.home
                    ? "Drop a file to preview it locally or choose a project."
                    : "Drop a STEP, STL or 3MF file here, or choose a saved model from the project."}
                </p>
                {snapshot?.home && (
                  <button className="primary" onClick={() => setProjects(true)}>
                    <FolderKanban /> Choose a project
                  </button>
                )}
                <button className="primary" onClick={() => file.current?.click()}>
                  <Upload />
                  Open model
                </button>
                {snapshot?.folder.writable && !snapshot.models.length && !snapshot.trash?.length && (
                  <button className="subtle" onClick={sample}>
                    <Boxes />
                    Create sample models here
                  </button>
                )}
                <small>Files are processed locally.</small>
              </div>
            )
          )}
          {!busy && (latestElsewhere || ((recentChanges || outside) && visible)) && (
            <div className="review-notices">
              {recentChanges && visible && stage.current && recentChanges.after.hash === index.hash && (
                <LiveChanges
                  revisions={recentChanges}
                  stage={stage.current}
                  split={setComparePair}
                  dismiss={() => setRecentChanges(undefined)}
                />
              )}
              {outside && visible && !error && (
                <div className="change-notice restore-view float" role="status">
                  <span>Model out of view</span>
                  <button
                    onClick={() => {
                      stage.current?.view("fit");
                      canvas.current?.focus({ preventScroll: true });
                    }}
                    aria-label="Bring model into view"
                  >
                    <Maximize /> Fit
                  </button>
                </div>
              )}
              {latestElsewhere && update && !error && (
                <div role="status" className="change-notice float" ref={activity.notice}>
                  <div className="notice-revision" title={update.model + "@v" + update.v}>
                    <span>{update.race ? "Concurrent edit" : update.v === 1 ? "New" : "Updated"} · {update.model}</span>
                    {" "}v{update.v}
                  </div>
                  <div className="notice-actions">
                    <button onClick={() => choose({ model: update.model })}>Show</button>
                    {canAddUpdate && (
                      <button onClick={() => void reference.add(latestElsewhere, setError)}>
                        Add to view
                      </button>
                    )}
                    <Button icon={<X />} name="Dismiss update" click={activity.dismiss} />
                  </div>
                </div>
              )}
            </div>
          )}
          <FocusCallout
            item={snapshot?.focus}
            writable={!!snapshot?.folder.writable}
            show={showFocus}
            stopFollowing={followingCamera ? () => setFollowingCamera(false) : undefined}
          />
          {error && (
            <div className="alert float" role="alert">
              <CircleAlert />
              <span>{error}</span>
              {(disconnected || snapshot?.problem) && snapshot?.projectsEnabled && (
                <button onClick={() => setProjects(true)}>Open folder</button>
              )}
              {!disconnected && target && !busy && !index && (
                <button onClick={() => setReload((old) => old + 1)}>Retry</button>
              )}
              {failedUpdate && !busy && index && (
                <button onClick={() => choose(failedUpdate.requested)}>Retry update</button>
              )}
              <Button name="Dismiss error" icon={<X />} click={() => setError("")} />
            </div>
          )}
        </section>
        {right && (
          <aside className="inspector" aria-label="Model inspector" ref={inspector}>
            {tab !== "Details" && <h2 className="sr-only">Model {tab.toLowerCase()}</h2>}
            <nav>
              {(["Details", "Notes", "Checks"] as Panel[]).map((t) => (
                <button key={t} aria-pressed={tab === t} onClick={() => setTab(t)}>
                  {t}
                  {t === "Notes" && notes.length ? " " + notes.length : ""}
                </button>
              ))}
              <Button name="Close inspector" icon={<X />} click={() => setRight(false)} />
            </nav>
            {tab === "Details" && index && (
              <>
                <h2>{title(target)}</h2>
                {snapshot?.canCopy && !snapshot.folder.writable && source && "file" in source && (
                  <NewProjectCopy key={"copy:" + sourceKey} file={source.file} hash={index.hash} />
                )}
                {snapshot?.folder.writable && source && (
                  <SaveVersion
                    key={sourceKey}
                    source={source}
                    hash={index.hash}
                    title={title(target) || ""}
                    latest={versions.at(-1)?.v}
                    names={[...snapshot.models, ...(snapshot.trash || [])].map((m) => m.name)}
                    saved={(name) => {
                      void refresh()
                        .then(() => choose({ model: name }))
                        .catch((e) => setError(human(e)));
                    }}
                  />
                )}
                {flags.section && flags.box && (
                  <BoxLimits
                    request={boxRequest}
                    bounds={dimensions?.bounds ?? index.bbox_mm}
                    value={flags.box}
                    update={(box) => setFlags({ ...flags, box })}
                  />
                )}
                {flags.section && !flags.box && sectionStats && stage.current && inspected && (
                  <SectionAnalysis
                    stage={stage.current}
                    source={inspected}
                    pose={pose}
                    playing={!!play}
                    flags={flags}
                    bounds={dimensions?.bounds ?? index.bbox_mm}
                    exploded={!!explode}
                  />
                )}
                {tool === "measure" &&
                  points.length > 0 &&
                  measuredFaces.every(Boolean) &&
                  stage.current &&
                  inspected && (
                    <FaceAnalysis
                      stage={stage.current}
                      source={inspected}
                      pose={pose}
                      playing={!!play}
                      refs={measuredFaces}
                      points={points}
                    />
                  )}
                {current && activeVersion && stage.current && ["mesh", "brep"].includes(index.kind) && (
                  <Comparison
                    key={modelRef}
                    stage={stage.current}
                    model={current.name}
                    current={activeVersion}
                    versions={versions}
                    split={setComparePair}
                    onBegin={() => setRecentChanges(undefined)}
                  />
                )}
                {dimensions?.approximate && <p>Posed dimensions · display mesh</p>}
                <dl>
                  <dt>Geometry</dt>
                  <dd>{index.kind}</dd>
                  <dt>Units</dt>
                  <dd>mm</dd>
                  {["X", "Y", "Z"].map((a, i) => (
                    <div className="pair" key={a}>
                      <dt>{a} size</dt>
                      <dd>
                        {fmt(
                          dimensions
                            ? dimensions.bounds[i + 3] - dimensions.bounds[i]
                            : index.bbox_mm[i + 3] - index.bbox_mm[i],
                        )}{" "}
                        mm
                      </dd>
                    </div>
                  ))}
                  <dt>Faces</dt>
                  <dd>{fmt(index.faces.rows.length)}</dd>
                  <dt>Triangles</dt>
                  <dd>{fmt(index.tess.tris)}</dd>
                </dl>
                {["asm", "mesh", "brep", "surface"].includes(index.kind) && (
                  <>
                    <SurfaceAppearance value={appearance} change={setAppearance} xray={flags.xray} />
                    <label className="shade-control" title="Shade nearby surfaces when the model is still">
                      <input type="checkbox" checked={shading} onChange={(e) => setShading(e.target.checked)} />
                      Ambient occlusion
                    </label>
                  </>
                )}
                {canMap && source && stage.current && (
                  <SurfaceChecks
                    draftAllowed={canDraft}
                    key={"maps:" + sourceKey + ":" + index.hash}
                    source={source}
                    hash={index.hash}
                    stage={stage.current}
                    plate={!!index.plate}
                    blocked={!!index.plate && (!!explode || !!hidden.size)}
                    section={flags.section}
                    requested={mapRequest}
                    closeRequest={() => setMapRequest(undefined)}
                  />
                )}
                {index.warn.map((w, i) => (
                  <p key={i} className="warning">
                    {w === "W_UNITS_ASSUMED"
                      ? "Unitless file. Confirm dimensions in millimeters."
                      : w === "W_VIEW_MATERIALS_SKIPPED"
                        ? "OBJ geometry only. External material libraries were skipped."
                        : w}
                  </p>
                ))}
                {joints.length > 0 && (
                  <>
                    <h3>
                      Motion{" "}
                      <Button
                        name="Reset pose"
                        icon={<RotateCcw />}
                        click={() => {
                          if (!clear()) return;
                          setPlay(undefined);
                          setPose({});
                          setExplode(0);
                        }}
                      />
                    </h3>
                    <Joints
                      joints={joints}
                      pose={pose}
                      span={span}
                      play={play}
                      start={(name) => {
                        if (clear()) setPlay(name);
                      }}
                      move={(name, value) => {
                        if (!clear()) return;
                        setPlay(undefined);
                        setPose({ ...pose, [name]: value });
                      }}
                    />
                  </>
                )}
                <h3>Selection</h3>
                {selectionReminder && <p role="status">{selectionReminder}</p>}
                <label className="pick-filter">
                  Pick
                  <select
                    aria-label="Selection filter"
                    value={filter}
                    onChange={(e) => {
                      if (clear()) setFilter(e.target.value as PickFilter);
                    }}
                  >
                    <option value="auto">Smart</option>
                    <option value="face">Faces</option>
                    <option value="edge" disabled={!index.edges.rows.length}>
                      Edges
                    </option>
                    <option value="vertex" disabled={!index.vertices.rows.length}>
                      Vertices
                    </option>
                    <option value="part" disabled={!parts.length}>
                      Parts
                    </option>
                  </select>
                </label>
                {selection ? (
                  <>
                    <code>{selectedRef || "Point"}</code>
                    <dl>
                      <dt>Shape</dt>
                      <dd>{selection.type || selection.kind}</dd>
                      {selection.area_mm2 != null && (
                        <>
                          <dt>Area</dt>
                          <dd>{fmt(selection.area_mm2)} mm²</dd>
                        </>
                      )}
                      {selection.radius_mm != null && (
                        <>
                          <dt>Radius</dt>
                          <dd>{fmt(selection.radius_mm)} mm</dd>
                        </>
                      )}
                    </dl>
                    <p>Picked at {fmtPoint(selection.at_mm)} mm</p>
                    <button className="subtle" onClick={fitSelection}>
                      <Maximize />
                      Fit selection
                    </button>
                    {selection.kind === "face" && selection.ref && stage.current && inspected && (
                      <FaceAnalysis
                        stage={stage.current}
                        source={inspected}
                        pose={pose}
                        playing={!!play}
                        refs={[selection.ref]}
                        points={points}
                      />
                    )}
                    {selectedRef && (
                      <button className="subtle" onClick={() => copy(selectedRef)}>
                        <Copy />
                        Copy reference
                      </button>
                    )}
                    {linked && (
                      <button className="subtle" onClick={() => setTab("Notes")}>
                        <MessageSquare />
                        Add a note
                      </button>
                    )}
                  </>
                ) : (
                  <p>
                    Click a face to inspect it.{" "}
                    {linked
                      ? "Agents in this workspace can read your selection with viewer.selection."
                      : "Open a saved workspace model to share selections."}
                  </p>
                )}
                {tool === "measure" && points.length > 0 && (
                  <>
                    <h3>Point distance</h3>
                    <h2>{measurement || "Pick a second point"}</h2>
                    {points.map((p, i) => (
                      <p key={i}>
                        {i ? "B" : "A"} · {fmtPoint(p)} mm
                      </p>
                    ))}
                    <p>
                      Point distance uses the display mesh. Face distance uses the nearest points on the source
                      geometry.
                    </p>
                  </>
                )}
                <Faces
                  key={"faces:" + sourceKey}
                  index={index}
                  active={selection?.ref}
                  choose={(ref) => {
                    if (!stage.current?.selectFace(ref)) setError("Show the part and try this face again.");
                  }}
                  focus={(ref) => {
                    if (!stage.current?.focusFace(ref)) setError("This face is hidden or unavailable.");
                  }}
                />
                {linked && (
                  <AskAI
                    key={"ask:" + sourceKey}
                    model={modelRef}
                    item={selection}
                    copy={copy}
                    client={client}
                    read={read.selection}
                  />
                )}
                {stage.current && <ExportImage stage={stage.current} key={"export:" + sourceKey} />}
              </>
            )}
            {tab === "Details" && !index && (
              <p>Open a model to see dimensions, named faces and assembly motion.</p>
            )}
            {tab === "Notes" && (
              <>
                <h3>Workspace notes</h3>
                {lastDeleted && (
                  <div className="deleted-note" role="status">
                    <span>Note #{lastDeleted.no} deleted</span>
                    <button
                      disabled={savingNote || !snapshot?.folder.writable}
                      onClick={() => void undoDelete()}
                      title="Restore the original note and its reply"
                    >
                      <Undo2 />
                      Undo deletion
                    </button>
                    <button disabled={savingNote} aria-label="Dismiss undo" onClick={() => setDeletedNotes([])}>
                      <X />
                    </button>
                  </div>
                )}
                <label className="pin-toggle">
                  <input type="checkbox" checked={showPins} onChange={(e) => setShowPins(e.target.checked)} />
                  Show pins on the model
                </label>
                {notes.length > 0 && <AskAI notes copy={copy} client={client} read={read.notes} />}
                {archivedDraft && (
                  <div className="draft-warning">
                    <p role="status">{archivedDraft.name} is in Trash. Your draft is still here.</p>
                    <button
                      onClick={() =>
                        changeModel({
                          action: "untrash",
                          name: archivedDraft.name,
                          v: archivedDraft.v,
                          expected: archivedDraft.hash,
                        })
                      }
                    >
                      Restore to continue
                    </button>
                  </div>
                )}
                {editNote && (
                  <article className="note-editor">
                    <strong>
                      {commenting ? "Replying to" : "Editing"} #{editNote.original.no} · {editNote.original.model}@v{editNote.original.v}
                    </strong>
                    {commenting && !editConflict && <p>{editNote.original.text}</p>}
                    {editConflict && (
                      <div className="draft-warning">
                        <p role="alert">
                          {!editingNow
                            ? "The original note is unavailable. You can still copy your draft."
                            : "This note changed elsewhere. Review the saved version before updating it."}
                        </p>
                        {editingNow && (
                          <>
                            <strong>Saved text</strong>
                            <p>{editingNow.text}</p>
                            <Conversation note={editingNow} />
                            {editingNow.verified && (
                              <button
                                onClick={() =>
                                  setEditNote({ ...editNote, original: editingNow, revision: snapshot!.notes.rev })
                                }
                              >
                                Keep my draft and review
                              </button>
                            )}
                          </>
                        )}
                      </div>
                    )}
                    <textarea
                      autoFocus
                      aria-label={commenting ? "Follow-up message" : "Edit note"}
                      maxLength={2000}
                      value={editText}
                      disabled={savingNote}
                      onChange={(e) => setEditText(e.target.value)}
                    />
                    {commenting ? (
                      <p>Saving a follow-up reopens this note in your project for your AI.</p>
                    ) : (
                      !!(editingNow?.reply || editingNow?.thread?.length) && <p>Saving reopens the note and keeps the conversation.</p>
                    )}
                    <button
                      className="primary"
                      disabled={savingNote || editConflict || !editText.trim() || !snapshot?.folder.writable}
                      onClick={() => changeNote(editNote.mode, editingNow)}
                    >
                      {commenting ? "Save follow-up" : "Save changes"}
                    </button>
                    <button onClick={() => copy(editText)}>Copy draft</button>
                    <button
                      disabled={savingNote}
                      onClick={() => {
                        setEditNote(undefined);
                        setEditText("");
                      }}
                    >
                      Cancel
                    </button>
                  </article>
                )}
                {!editNote && (draftAt || (selection && linked)) ? (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      void changeNote("add");
                    }}
                  >
                    <code>
                      {draftAt
                        ? draftAt.model + "@v" + draftAt.v + (draftAt.pick.ref ? "::" + draftAt.pick.ref : "")
                        : selectedRef}
                    </code>
                    <textarea
                      maxLength={2000}
                      aria-label="Note text"
                      value={draft}
                      placeholder="What should change on this face?"
                      disabled={savingNote}
                      onChange={(e) => {
                        const value = e.target.value;
                        if (!value && linked) setDraftAt(undefined);
                        else if (!draftAt && current && v && index && selection)
                          setDraftAt({
                            model: current.name,
                            v,
                            hash: index.hash,
                            pose,
                            pick: selection,
                            camera: stage.current?.cameraState(),
                          });
                        setDraft(value);
                      }}
                    />
                    <button
                      type="submit"
                      className="primary"
                      disabled={savingNote || !draftAvailable || !draft.trim()}
                    >
                      Save note
                    </button>
                    {draftAt && (
                      <>
                        <button type="button" onClick={() => copy(draft)}>
                          Copy draft
                        </button>
                        <button
                          type="button"
                          disabled={savingNote}
                          onClick={() => {
                            setDraftAt(undefined);
                            setDraft("");
                          }}
                        >
                          Discard draft
                        </button>
                      </>
                    )}
                  </form>
                ) : (
                  !editNote && (
                    <p>
                      {linked ? "Select a face to pin a note." : "Open a saved workspace model to pin a note."}
                    </p>
                  )
                )}
                {notes
                  .slice()
                  .reverse()
                  .map((n) => (
                    <article key={n.id}>
                      <button disabled={!n.verified} className="note-link" onClick={() => showNote(n)}>
                        #{n.no} · {n.model}@v{n.v} · {n.status}
                      </button>
                      <p>{n.text}</p>
                      {read.noteLabels.has(n.id) && (
                        <small className="read-receipt">{read.noteLabels.get(n.id)}</small>
                      )}
                      <Conversation note={n} />
                      {n.verified ? (
                        <>
                          <button
                            disabled={savingNote || !!editNote || !snapshot?.folder.writable}
                            onClick={() => compose(n, "comment")}
                          >
                            Reply
                          </button>
                          <button
                            disabled={savingNote || !!editNote || !snapshot?.folder.writable}
                            onClick={() => changeNote(n.status === "done" ? "reopen" : "done", n)}
                          >
                            {n.status === "done" ? "Reopen" : "Mark done"}
                          </button>
                          <button
                            disabled={savingNote || !!editNote || !snapshot?.folder.writable}
                            onClick={() => compose(n, "edit")}
                          >
                            Edit
                          </button>
                        </>
                      ) : (
                        <p className="warning">
                          Unverified note from this folder. Read it before adopting it as your own.
                        </p>
                      )}
                      {confirm?.id === n.id && JSON.stringify(confirm) === JSON.stringify(n) ? (
                        <>
                          <button
                            disabled={savingNote || !snapshot?.folder.writable}
                            onClick={() => changeNote(n.verified ? "delete" : "adopt", n)}
                          >
                            {n.verified ? "Confirm deletion" : "Confirm adoption"}
                          </button>
                          <button onClick={() => setConfirm(undefined)}>Cancel</button>
                        </>
                      ) : (
                        <button
                          disabled={savingNote || !!editNote || !snapshot?.folder.writable}
                          onClick={() => setConfirm(n)}
                        >
                          {n.verified ? "Delete" : "Adopt note"}
                        </button>
                      )}
                    </article>
                  ))}
              </>
            )}
            {tab === "Checks" && (
              <>
                <h3>Reports for this version</h3>
                {!results.length && !overlay && (
                  <p>
                    Run a check or measurement with your AI or the CLI on this saved model. Results appear here.
                  </p>
                )}
                {results.map((r, i) => (
                  <button className="row" key={r.id + i} onClick={() => void loadReport(r.id)}>
                    <span>
                      {r.op.split("@")[0]}
                      <small className={canDisplayField(r.op) ? "field-summary" : undefined}>
                        {r.verdict ?? "Measured"}
                        {(!canDisplayField(r.op) || r.findings > 0) && (" · " + r.findings + (r.findings === 1 ? " finding" : " findings"))}
                        {canDisplayField(r.op) && <> · <span>{r.id}</span></>}
                      </small>
                    </span>
                    <ChevronDown />
                  </button>
                ))}
                {overlay && (
                  <article>
                    <b>{overlay.op}</b>
                    <p>{overlay.summary}</p>
                    {typeof overlay.op === "string" &&
                      canDisplayField(overlay.op) &&
                      overlay.model === modelRef &&
                      visible &&
                      current &&
                      v &&
                      stage.current && (
                        <SolverField
                          operation={overlay.op.split("@")[0]}
                          key={JSON.stringify([overlay.result, modelRef, index.hash])}
                          stage={stage.current}
                          model={current.name}
                          v={v}
                          hash={index.hash}
                          result={overlay.result}
                          parts={parts.map((p) => p.name)}
                          blocked={
                            !!play ||
                            !!explode ||
                            !!hidden.size ||
                            joints.some(
                              (j) => !j.driver && Math.abs((pose[j.name] ?? j.home) - j.home) > 1e-8,
                            )
                          }
                          section={flags.section}
                          copy={copy}
                        />
                      )}
                    {overlay.dimension && overlay.model === modelRef && (
                      <>
                        <p>
                          {overlay.dimension.mode === "min" ? "Minimum" : "Maximum"} distance ·{" "}
                          {overlay.dimension.distance_mm.toLocaleString("en-US", { maximumSignificantDigits: 8 })} mm
                          {overlay.dimension.abs_mm != null && " ± " + overlay.dimension.abs_mm + " mm"}
                        </p>
                        <button className="primary" onClick={() => replayDistance(overlay)}>
                          Show dimension
                        </button>
                      </>
                    )}
                    {overlay.model === modelRef && !overlay.dimension && (
                      <MotionReport
                        report={overlay}
                        replay={(nextPose) => {
                          if (!index || !clear()) return;
                          const hash = index.hash;
                          setPose(nextPose);
                          setPlay(undefined);
                          setHidden(new Set());
                          setExplode(0);
                          setTab("Details");
                          requestAnimationFrame(() => {
                            if (last.current?.index.hash === hash) stage.current?.view("fit");
                          });
                        }}
                      />
                    )}
                    {overlay.checks.map((c, i) => (
                      <p key={i} title={typeof c.value === "number" ? String(c.value) + " " + c.unit : undefined}>
                        {c.id} · {c.status} ·{" "}
                        {typeof c.value === "number"
                          ? c.value.toLocaleString("en-US", { maximumSignificantDigits: 7 })
                          : String(c.value)}{" "}
                        {c.unit === "mm2" ? "mm²" : c.unit === "mm3" ? "mm³" : c.unit}
                      </p>
                    ))}
                    {overlay.findings.map((f, i) => (
                      <button
                        key={i}
                        className="row"
                        aria-pressed={pickedFinding === findingLetter(i)}
                        onClick={() => showFinding(i)}
                      >
                        {findingLetter(i)} · {f.code} {f.hint}
                      </button>
                    ))}
                    {pickedFinding && current && (
                      <button
                        className="subtle"
                        onClick={() =>
                          copy(
                            "Review finding " +
                              overlay.result +
                              "/" +
                              pickedFinding +
                              " on " +
                              modelRef +
                              " in the CAD_For_AI viewer. Check viewer.selection, the report and pose before suggesting a change.",
                          )
                        }
                      >
                        <Copy /> Copy finding for AI
                      </button>
                    )}
                  </article>
                )}
              </>
            )}
          </aside>
        )}
      </div>
      <footer>
        <span className="status">{copied ? "Copied" : tip}</span>
        <span className="grow" />
        {snapshot && !snapshot.home && <ActivityLog snapshot={snapshot} history={activity.history} copy={copy} />}
        <span>{linked ? "Shared workspace" : "Read-only preview"}</span>
        <KeyboardHelp
          enabled={prefs.shortcuts}
          mouse={prefs.mouse ?? "orbit"}
          changeMouse={mouseSetting}
          available={visible}
          view={(dir) => {
            stage.current?.view(dir);
            canvas.current?.focus({ preventScroll: true });
          }}
        />
        <span>mm</span>
      </footer>
      {dragging && <div className="drop">Drop to inspect locally</div>}
    </main>
  );
}

function ViewerRoot() {
  // The desktop shell blocks page navigation. Remount to get fresh canvases
  // without navigating, reusing a launch code or weakening that restriction.
  const [attempt, setAttempt] = useState(0);
  const [stopped, setStopped] = useState(false);
  if (stopped) return (
    <section className="session-stopped" role="status">
      <h1>Viewer stopped</h1>
      <p>Your saved projects are unchanged. You can close this tab.</p>
    </section>
  );
  return <App key={attempt} retryGraphics={() => setAttempt((n) => n + 1)} stopped={() => setStopped(true)} />;
}

createRoot(document.getElementById("root")!).render(<ViewerRoot />);

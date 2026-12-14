import { useState, useEffect, useRef, useMemo, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import {
  Box,
  Boxes,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  Copy,
  Cuboid,
  Eye,
  EyeOff,
  FileBox,
  FolderKanban,
  FolderOpen,
  Grid3X3,
  House,
  Layers,
  Maximize,
  MessageSquare,
  Moon,
  MousePointer2,
  PanelLeft,
  PanelRight,
  Pause,
  PenLine,
  Play,
  RotateCcw,
  Ruler,
  ScanLine,
  Scissors,
  Sun,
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
  type Prefs,
  type Snapshot,
  type Source,
  type Index,
  type Vec,
  type Joint,
  type Pose,
  type Note,
  type Overlay,
} from "./api/client";
import { Stage, defaults } from "./viewport/scene";
import { Comparison } from "./Comparison";
import { FaceAnalysis, SectionAnalysis } from "./Inspection";
import { SaveVersion } from "./SaveVersion";
import { ConnectClient } from "./ConnectClient";
import { Projects } from "./Projects";
import { ExportImage } from "./ExportImage";
import "../../prototype/css/tokens.css";
import "./style.css";

type Target = { model: string; v?: number } | { file: string; name: string };
type Tool = "select" | "measure" | "pin";
type Panel = "Details" | "Notes" | "Checks";
const systemTheme = matchMedia("(prefers-color-scheme: dark)");
const fmt = (n: number) => n.toLocaleString("en-US", { maximumFractionDigits: 4 });
const label = (s: string) => s.replaceAll("_", " ");
const fmtPoint = (xyz: Vec) => xyz.map(fmt).join(", ");
const title = (t: Target | null) => t && ("model" in t ? t.model : t.name);
const human = (err: unknown) => (err instanceof Error ? err.message : String(err));
const dist = (a: Vec, b: Vec) => Math.hypot(...a.map((v, i) => v - b[i]));
const webAccept = ".stl,.step,.stp,.brep,.iges,.igs,.3mf,.ply,.off,.dxf,.xyz,.pts";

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

function App() {
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [target, setTarget] = useState<Target | null>(null);
  const [index, setIndex] = useState<Index>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("Connecting to local engine");
  const [online, setOnline] = useState(false);
  const [disconnected, setDisconnected] = useState(false);
  const [left, setLeft] = useState(innerWidth > 1100);
  const [right, setRight] = useState(innerWidth > 830);
  const [tab, setTab] = useState<Panel>("Details");
  const [projects, setProjects] = useState(false);
  const [prefs, setPrefs] = useState<Prefs>({
    theme: "system",
    shortcuts: true,
  });
  const [systemDark, setSystemDark] = useState(systemTheme.matches);
  const dark = prefs.theme === "system" ? systemDark : prefs.theme === "dark";
  const shortcut = (name: string, key: string) => (prefs.shortcuts ? name + " (" + key + ")" : name);
  const [selection, setSelection] = useState<Selection>();
  const [hover, setHover] = useState("");
  const [flags, setFlags] = useState(defaults);
  const [ortho, setOrtho] = useState(false);
  const [tool, setTool] = useState<Tool>("select");
  const [points, setPoints] = useState<Vec[]>([]);
  const [measuredFaces, setMeasuredFaces] = useState<string[]>([]);
  const [sectionStats, setSectionStats] = useState(false);
  const [draft, setDraft] = useState("");
  const [pose, setPose] = useState<Pose>({});
  const [play, setPlay] = useState<string>();
  const [explode, setExplode] = useState(0);
  const [hidden, setHidden] = useState(new Set<string>());
  const [overlay, setOverlay] = useState<Overlay>();
  const [copied, setCopied] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [moveAI, setMoveAI] = useState(false);
  const [editNote, setEditNote] = useState<string>();
  const [editText, setEditText] = useState("");
  const [confirm, setConfirm] = useState<string>();
  const pendingNote = useRef<Note | null>(null);
  const inspector = useRef<HTMLElement>(null);
  const stage = useRef<Stage | null>(null),
    canvas = useRef<HTMLCanvasElement>(null),
    cube = useRef<HTMLDivElement>(null),
    file = useRef<HTMLInputElement>(null);
  const last = useRef<string>("");
  const latestState = useRef(0);
  const revision = useRef(0);
  const writes = useRef(Promise.resolve());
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
  const linked = !!(snapshot?.folder.writable && current && index && source && "model" in source);
  const activeVersion = current?.versions.find((row) => row.v === v);
  const joints = useMemo(() => (index ? records<Joint>(index.joints) : []), [index]);
  const parts = useMemo(() => (index ? records<{ name: string; hue: number }>(index.parts) : []), [index]);
  const notes = snapshot?.notes.notes || [];
  const results = [...(snapshot?.results || [])]
    .reverse()
    .filter(
      (row) => current && Object.values(row.inputs ?? {}).includes(modelRef) && !row.op?.startsWith("viewer."),
    );
  const refresh = async () => {
    const id = ++latestState.current;
    const state = await api<Snapshot>("state");
    if (id !== latestState.current) return;
    revision.current = Math.max(revision.current, state.selection.rev);
    setSnapshot(state);
  };
  function choose(next: Target) {
    if ("file" in next && target && "file" in target && next.file === target.file) setReload((n) => n + 1);
    setError("");
    setTarget(next);
    setTab("Details");
    if (innerWidth <= 1100) setLeft(false);
  }
  useEffect(() => {
    const narrow = matchMedia("(max-width:1100px)");
    const hide = () => {
      if (narrow.matches) setLeft(false);
    };
    narrow.addEventListener("change", hide);
    return () => narrow.removeEventListener("change", hide);
  }, []);
  useEffect(() => {
    inspector.current?.scrollTo(0, 0);
  }, [tab, sourceKey]);
  useEffect(() => {
    const cancel = new AbortController();
    try {
      const view = new Stage(canvas.current!, cube.current!);
      stage.current = view;
      view.onHover = (name) => setHover(name ?? "");
    } catch {
      setError("WebGL 2 is unavailable. Use a browser with hardware acceleration enabled.");
      setBusy("");
      return;
    }
    const heartbeat = setInterval(() => api("alive", {}).catch(() => setOnline(false)), 240000);
    connect()
      .then((initial) => {
        if (cancel.signal.aborted) return;
        setSnapshot(initial);
        void api<Prefs>("prefs", undefined, cancel.signal)
          .then(setPrefs)
          .catch(() => {});
        revision.current = initial.selection.rev;
        setBusy("");
        const model = initial.models.slice().sort((a, b) => b.versions.at(-1)!.time - a.versions.at(-1)!.time)[0];
        if (model) setTarget({ model: model.name });
        else if (initial.files.length === 1)
          setTarget({
            file: initial.files[0].path,
            name: initial.files[0].path,
          });
        else if (initial.files.length) setLeft(true);
        void watch(initial, cancel.signal, refresh, setOnline).catch((e) => {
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
      clearInterval(heartbeat);
      stage.current?.dispose();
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
    if (stage.current) stage.current.shortcuts = prefs.shortcuts;
  }, [prefs.shortcuts]);
  // Never save a thumbnail of a temporary upload or an isolated file preview.
  const canPreview = !!(snapshot?.projectsEnabled && (current || generation));
  useEffect(() => {
    if (!index || !canPreview) return;
    const timer = setTimeout(() => {
      const image = stage.current?.thumbnail();
      if (image) void api("thumbnail", { image }).catch(() => {});
    }, 350);
    return () => clearTimeout(timer);
  }, [index, canPreview]);
  useEffect(() => {
    if (snapshot && !busy && !target && snapshot.models.length) choose({ model: snapshot.models[0].name });
  }, [snapshot, target, busy]);
  useEffect(() => {
    if (!source || !stage.current) {
      if (target) {
        setIndex(undefined);
        setBusy("");
        setError("This revision is unavailable. Select another model.");
      }
      return;
    }
    const ctrl = new AbortController();
    const view = stage.current,
      name = title(target) ?? "";
    setBusy("Preparing " + name);
    setError("");
    setPlay(undefined);
    setPose({});
    setHidden(new Set());
    setExplode(0);
    setIndex(undefined);
    setSelection(undefined);
    setOverlay(undefined);
    setPoints([]);
    setHover("");
    setDraft("");
    setTool("select");
    view.mark([]);
    view.hover();
    view.select();
    loadView(source, ctrl.signal)
      .then(async (data) => {
        if (ctrl.signal.aborted) return;
        if (activeVersion && activeVersion.hash !== data.index.hash)
          throw Error("Workspace and display versions differ. Reload the model.");
        await view.load(data.index, data.glb, last.current === name && !!current);
        if (!ctrl.signal.aborted) {
          last.current = name;
          setIndex(data.index);
          setBusy("");
          const note = pendingNote.current;
          if (note && note.model === current?.name && note.v === v) displayNote(note);
          pendingNote.current = null;
        }
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) {
          setIndex(undefined);
          setError(human(e));
          setBusy("");
        }
      });
    return () => ctrl.abort();
  }, [sourceKey, activeVersion?.hash]);
  useEffect(() => {
    stage.current?.style(flags);
  }, [flags]);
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
    if (!j?.range) return;
    const [lo, hi] = j.range;
    const start = performance.now();
    let frame = 0;
    const tick = (t: number) => {
      setPose((p) => ({
        ...p,
        [j.name]: lo + (hi - lo) * (0.5 - 0.5 * Math.cos(((t - start) * Math.PI) / 2400)),
      }));
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [play, joints]);
  const clear = () => {
    if (selection) publish();
    setMeasuredFaces([]);
    setPoints([]);
    stage.current?.mark([]);
    setSelection(undefined);
    stage.current?.select();
    setDraft("");
    setTool("select");
  };
  const activate = (next: Tool) => {
    clear();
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
  const publish = (hit?: Selection) => {
    if (!linked) return;
    const payload = hit ? { ...identity(), items: [{ ...hit, ref: hit.ref || null }] } : { active: false };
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
    setPlay(undefined);
    if (!hit) {
      clear();
      return;
    }
    if (tool === "measure") {
      const next = points.length === 1 ? [points[0], hit.at_mm] : [hit.at_mm];
      setMeasuredFaces(points.length === 1 ? [measuredFaces[0], hit.ref] : [hit.ref]);
      setPoints(next);
      stage.current?.mark(next);
      setTab("Details");
      if (innerWidth > 830) setRight(true);
      return;
    }
    setSelection(hit);
    stage.current?.select(hit.ref);
    setTab(tool === "pin" ? "Notes" : "Details");
    if (innerWidth > 830 || tool === "pin") setRight(true);
    publish(hit);
  };
  useEffect(() => {
    if (stage.current) stage.current.onPick = pick;
  });
  const toggle = (k: "edges" | "grid" | "section" | "xray") => {
    if (k === "section") setSectionStats(false);
    setFlags((f) => ({ ...f, [k]: !f[k] }));
  };
  const project = () => setOrtho(stage.current?.projection() ?? false);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (document.querySelector("dialog[open]")) return;
      if (e.key === "Escape") {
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
  }, [index, linked, selection, prefs.shortcuts]);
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
  async function localFile(input?: File) {
    if (!input) return;
    setError("");
    setBusy("Reading " + input.name);
    try {
      choose(await upload(input));
    } catch (e) {
      setError(human(e));
      setBusy("");
    }
  }
  async function changeNote(action: string, note?: Note) {
    try {
      const fields = note
        ? { id: note.id, text: action === "edit" ? editText.trim() : undefined }
        : {
            ...identity(),
            ref: selection?.ref || null,
            at_mm: selection?.at_mm,
            normal: selection?.normal,
            text: draft.trim(),
          };
      await api("notes", { action, base_rev: snapshot?.notes.rev, ...fields });
      if (!note) {
        setDraft("");
        setTool("select");
      }
      setConfirm(undefined);
      setEditNote(undefined);
      await refresh();
    } catch (e) {
      setError(human(e));
      await refresh().catch(() => {});
    }
  }
  function showNote(note: Note) {
    if (!note.verified) return;
    if (note.model !== current?.name || v !== note.v) {
      pendingNote.current = note;
      choose({ model: note.model, v: note.v });
      return;
    }
    displayNote(note);
  }
  function displayNote(note: Note) {
    clear();
    setTab("Notes");
    setSelection(undefined);
    setPoints([]);
    setTool("select");
    setPlay(undefined);
    setPose(note.pose);
    setExplode(0);
    setHidden(new Set());
    stage.current?.select(note.ref);
    stage.current?.mark(note.at_mm ? [note.at_mm] : []);
    requestAnimationFrame(() => stage.current?.view("fit"));
  }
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
          : "Drag to orbit · Scroll to zoom · Right-drag to pan";
  const selectedRef = selection?.ref && (linked ? modelRef + "::" : "") + selection.ref;
  const versions = current?.versions ?? [];
  const versionPos = versions.findIndex((row) => row.v === v);
  const visible = !!index && !busy;
  return (
    <main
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
            name="Projects"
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
      {projects && snapshot?.projectsEnabled && (
        <Projects
          close={() => setProjects(false)}
          openFile={() => {
            setProjects(false);
            file.current?.click();
          }}
          current={snapshot.folder.root}
          changed={setPrefs}
        />
      )}
      <div className="work">
        {left && (
          <aside className="browser">
            <div className="panel-title">
              Project <Button name="Close project" icon={<X />} click={() => setLeft(false)} />
            </div>
            <h3>
              Models <small>{snapshot?.models.length || 0}</small>
            </h3>
            {snapshot?.models.map((m) => (
              <button
                className={"row" + (current?.name === m.name ? " chosen" : "")}
                key={m.name}
                onClick={() => choose({ model: m.name })}
              >
                {m.kind === "asm" ? <Boxes /> : <Box />}
                <span>
                  <b>{label(m.name)}</b>
                  <small>
                    {m.kind} · {m.versions.length} {m.versions.length === 1 ? "version" : "versions"}
                  </small>
                </span>
              </button>
            ))}
            {!snapshot?.models.length && (
              <p>No saved models yet. Models your agent saves in this workspace will appear here.</p>
            )}
            {parts.length > 0 && (
              <>
                <h3>
                  Parts <small>{parts.length}</small>
                </h3>
                {parts.map((p) => (
                  <button
                    key={p.name}
                    className="row"
                    onClick={() => {
                      const s = new Set(hidden);
                      if (s.has(p.name)) s.delete(p.name);
                      else s.add(p.name);
                      setHidden(s);
                    }}
                  >
                    {hidden.has(p.name) ? <EyeOff /> : <Eye />}
                    {p.name}
                  </button>
                ))}
                <label className="range">
                  Explode <output>{Math.round(explode * 100)}%</output>
                  <input
                    type="range"
                    min="0"
                    max="1"
                    step=".01"
                    value={explode}
                    onChange={(e) => setExplode(+e.target.value)}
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
            {snapshot?.folder.writable && (
              <>
                <h3>AI workspace</h3>
                <ConnectClient />
                {snapshot.ai.sessions.map((s, i) => (
                  <p key={i}>
                    {s.name} ·{" "}
                    {s.here ? (s.following ? "Following here" : "Pinned here") : "Working in " + s.folder}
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
            {snapshot && (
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
            style={{ visibility: visible ? "visible" : "hidden" }}
          />
          <div className="orientation" hidden={!visible}>
            <div ref={cube} />
            <div className="float">
              <Button name="Home view" icon={<House />} click={() => stage.current?.view("iso")} />
              <Button name="Fit model" icon={<Maximize />} click={() => stage.current?.view("fit")} />
              <Button name="Orthographic projection" icon={<Cuboid />} active={ortho} click={project} />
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
                    value={flags.axis}
                    onChange={(e) =>
                      setFlags({
                        ...flags,
                        axis: e.target.value as "x" | "y" | "z",
                      })
                    }
                  >
                    <option value="x">X</option>
                    <option value="y">Y</option>
                    <option value="z">Z</option>
                  </select>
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
                  <Button name="Close section" icon={<X />} click={() => toggle("section")} />
                </div>
              )}
              {tool === "measure" && <output className="reading float">{tip}</output>}
              {current && versions.length > 1 && (
                <div className="timeline float">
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
                  <select
                    aria-label="Model revision"
                    value={v}
                    onChange={(e) => choose({ model: current.name, v: +e.target.value })}
                  >
                    {versions.map((r) => (
                      <option key={r.v} value={r.v}>
                        v{r.v} {r.op?.split("@")[0]}
                      </option>
                    ))}
                  </select>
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
                    <button onClick={() => choose({ model: current.name })}>Follow latest</button>
                  )}
                </div>
              )}
            </>
          )}
          {busy ? (
            <div className="loading float" role="status">
              {busy}…
            </div>
          ) : (
            !index && (
              <div className="empty">
                <span className="big-icon">
                  <Boxes />
                </span>
                <h1>Inspect a model</h1>
                <p>Drop a STEP, STL or 3MF file here, or choose a saved model from the project.</p>
                <button className="primary" onClick={() => file.current?.click()}>
                  <Upload />
                  Open model
                </button>
                {snapshot?.folder.writable && !snapshot.models.length && (
                  <button className="subtle" onClick={sample}>
                    <Boxes />
                    Create sample models here
                  </button>
                )}
                <small>Files are processed locally.</small>
              </div>
            )
          )}
          {error && (
            <div className="alert float" role="alert">
              <CircleAlert />
              <span>{error}</span>
              <Button name="Dismiss error" icon={<X />} click={() => setError("")} />
            </div>
          )}
        </section>
        {right && (
          <aside className="inspector" ref={inspector}>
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
                {snapshot?.folder.writable && source && (
                  <SaveVersion
                    key={sourceKey}
                    source={source}
                    hash={index.hash}
                    title={title(target) || ""}
                    latest={versions.at(-1)?.v}
                    names={snapshot.models.map((m) => m.name)}
                    saved={(name) => {
                      void refresh()
                        .then(() => choose({ model: name }))
                        .catch((e) => setError(human(e)));
                    }}
                  />
                )}
                {flags.section && sectionStats && stage.current && inspected && (
                  <SectionAnalysis
                    stage={stage.current}
                    source={inspected}
                    pose={pose}
                    playing={!!play}
                    flags={flags}
                    bounds={index.bbox_mm}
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
                  />
                )}
                <dl>
                  <dt>Geometry</dt>
                  <dd>{index.kind}</dd>
                  <dt>Units</dt>
                  <dd>mm</dd>
                  {["X", "Y", "Z"].map((a, i) => (
                    <div className="pair" key={a}>
                      <dt>{a} size</dt>
                      <dd>{fmt(index.bbox_mm[i + 3] - index.bbox_mm[i])} mm</dd>
                    </div>
                  ))}
                  <dt>Faces</dt>
                  <dd>{fmt(index.faces.rows.length)}</dd>
                  <dt>Triangles</dt>
                  <dd>{fmt(index.tess.tris)}</dd>
                </dl>
                {index.warn.map((w, i) => (
                  <p key={i} className="warning">
                    {w === "W_UNITS_ASSUMED" ? "Unitless file. Confirm dimensions in millimeters." : w}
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
                          clear();
                          setPlay(undefined);
                          setPose({});
                          setExplode(0);
                        }}
                      />
                    </h3>
                    {joints.map((j) => (
                      <div key={j.name} className="joint">
                        <strong>{label(j.name)}</strong>
                        {j.driver || j.kind === "fixed" ? (
                          <small>{j.driver ? "Driven by " + j.driver : "Fixed"}</small>
                        ) : (
                          <>
                            <output>
                              {fmt(pose[j.name] ?? j.home)} {j.unit}
                            </output>
                            {j.range ? (
                              <div className="control">
                                <Button
                                  name={play === j.name ? "Pause motion" : "Play " + j.name}
                                  icon={play === j.name ? <Pause /> : <Play />}
                                  click={() => {
                                    clear();
                                    setPlay(play === j.name ? undefined : j.name);
                                  }}
                                />
                                <input
                                  type="range"
                                  aria-label={j.name}
                                  min={j.range[0]}
                                  max={j.range[1]}
                                  step="any"
                                  value={pose[j.name] ?? j.home}
                                  onChange={(e) => {
                                    clear();
                                    setPlay(undefined);
                                    setPose({
                                      ...pose,
                                      [j.name]: +e.target.value,
                                    });
                                  }}
                                />
                              </div>
                            ) : (
                              <input
                                aria-label={j.name}
                                type="number"
                                step="any"
                                value={pose[j.name] ?? j.home}
                                onChange={(e) => {
                                  clear();
                                  setPlay(undefined);
                                  setPose({
                                    ...pose,
                                    [j.name]: +e.target.value,
                                  });
                                }}
                              />
                            )}
                          </>
                        )}
                      </div>
                    ))}
                  </>
                )}
                <h3>Selection</h3>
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
                {stage.current && <ExportImage stage={stage.current} key={sourceKey} />}
              </>
            )}
            {tab === "Details" && !index && (
              <p>Open a model to see dimensions, named faces and assembly motion.</p>
            )}
            {tab === "Notes" && (
              <>
                <h3>Workspace notes</h3>
                {selection && linked ? (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      void changeNote("add");
                    }}
                  >
                    <code>{selectedRef}</code>
                    <textarea
                      maxLength={2000}
                      aria-label="Note text"
                      value={draft}
                      placeholder="What should change on this face?"
                      onChange={(e) => setDraft(e.target.value)}
                    />
                    <button type="submit" className="primary" disabled={!draft.trim()}>
                      Save note
                    </button>
                  </form>
                ) : (
                  <p>{linked ? "Select a face to pin a note." : "Open a saved workspace model to pin a note."}</p>
                )}
                {notes
                  .slice()
                  .reverse()
                  .map((n) => (
                    <article key={n.id}>
                      <button disabled={!n.verified} className="note-link" onClick={() => showNote(n)}>
                        #{n.no} · {n.model}@v{n.v} · {n.status}
                      </button>
                      {editNote === n.id ? (
                        <>
                          <textarea
                            aria-label="Edit note"
                            maxLength={2000}
                            value={editText}
                            onChange={(e) => setEditText(e.target.value)}
                          />
                          <button disabled={!editText.trim()} onClick={() => changeNote("edit", n)}>
                            Save changes
                          </button>
                          <button onClick={() => setEditNote(undefined)}>Cancel</button>
                        </>
                      ) : (
                        <p>{n.text}</p>
                      )}
                      {n.reply && <p className="reply">{n.reply}</p>}
                      {n.verified ? (
                        <>
                          <button onClick={() => changeNote(n.status === "done" ? "reopen" : "done", n)}>
                            {n.status === "done" ? "Reopen" : "Mark done"}
                          </button>
                          <button
                            onClick={() => {
                              setEditText(n.text);
                              setEditNote(n.id);
                            }}
                          >
                            Edit
                          </button>
                        </>
                      ) : (
                        <p className="warning">
                          Unverified note from this folder. Read it before adopting it as your own.
                        </p>
                      )}
                      {confirm === n.id ? (
                        <>
                          <button onClick={() => changeNote(n.verified ? "delete" : "adopt", n)}>
                            {n.verified ? "Confirm deletion" : "Confirm adoption"}
                          </button>
                          <button onClick={() => setConfirm(undefined)}>Cancel</button>
                        </>
                      ) : (
                        <button onClick={() => setConfirm(n.id)}>{n.verified ? "Delete" : "Adopt note"}</button>
                      )}
                    </article>
                  ))}
              </>
            )}
            {tab === "Checks" && (
              <>
                <h3>Reports for this version</h3>
                {!results.length && (
                  <p>
                    Run a check or measurement with your AI or the CLI on this saved model. Results appear here.
                  </p>
                )}
                {results.map((r, i) => (
                  <button
                    className="row"
                    key={r.id + i}
                    onClick={() =>
                      api<Overlay>("overlay?result=" + encodeURIComponent(r.id))
                        .then(setOverlay)
                        .catch((e) => setError(human(e)))
                    }
                  >
                    <span>
                      {r.op.split("@")[0]}
                      <small>
                        {r.verdict ?? "Measured"} · {r.findings} findings
                      </small>
                    </span>
                    <ChevronDown />
                  </button>
                ))}
                {overlay && (
                  <article>
                    <b>{overlay.op}</b>
                    <p>{overlay.summary}</p>
                    {overlay.pose && Object.keys(overlay.pose).length > 0 && (
                      <button
                        className="primary"
                        onClick={() => {
                          clear();
                          setPose(overlay.pose);
                          setPlay(undefined);
                          setTab("Details");
                        }}
                      >
                        Show this pose
                      </button>
                    )}
                    {overlay.checks.map((c, i) => (
                      <p key={i}>
                        {c.id} · {c.status} · {String(c.value)} {c.unit}
                      </p>
                    ))}
                    {overlay.findings.map((f, i) => (
                      <button
                        key={i}
                        className="row"
                        onClick={() => {
                          setPlay(undefined);
                          clear();
                          setPose(overlay.pose || {});
                          setExplode(0);
                          stage.current?.select(f.ref);
                          stage.current?.mark(f.at ? [f.at] : []);
                        }}
                      >
                        {f.code} {f.hint}
                      </button>
                    ))}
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
        <span>{linked ? "Shared workspace" : "Read-only preview"}</span>
        <span>mm</span>
      </footer>
      {dragging && <div className="drop">Drop to inspect locally</div>}
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<App />);

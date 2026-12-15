import { useEffect, useRef, useState } from "react";
import {
  Boxes,
  CircleAlert,
  FileBox,
  Folder,
  FolderOpen,
  FolderPlus,
  Keyboard,
  Monitor,
  Pin,
  PinOff,
  X,
} from "lucide-react";
import { api, switchProject, type Prefs } from "./api/client";
import { FolderPicker } from "./FolderPicker";
import "./Projects.css";

type Recent = {
  id: string;
  name: string;
  path: string;
  available: boolean;
  pinned: boolean;
  time: number;
  thumbnail: string | null;
};
type Home = { projectsDir: string; items: Recent[]; prefs: Prefs };
type Props = {
  close: () => void;
  openFile: () => void;
  current: string;
  welcome?: boolean;
  engine?: string;
  drop: (file: File) => void;
  beforeLeave: () => boolean;
  sessions: React.ReactNode;
  changed: (prefs: Prefs) => void;
};

function lastOpened(seconds: number) {
  const age = Math.max(0, Math.floor(Date.now() / 1000 - seconds));
  if (age < 60) return "Just now";
  if (age < 3600) return Math.floor(age / 60) + " min ago";
  if (age < 86400) return Math.floor(age / 3600) + " h ago";
  if (age < 172800) return "Yesterday";
  return new Date(seconds * 1000).toLocaleDateString();
}

function ProjectPath({ path, id }: { path: string; id?: string }) {
  const split = Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\"));
  return (
    <bdi dir="ltr" id={id} className="projects-path" title={path}>
      {split > 0 && <span>{path.slice(0, split)}</span>}
      <span>{split > 0 ? path.slice(split) : path}</span>
    </bdi>
  );
}

function Preview({ thumbnail }: Pick<Recent, "thumbnail">) {
  const [failed, setFailed] = useState(false);
  return (
    <span className="projects-preview">
      {thumbnail && !failed && thumbnail.startsWith("data:image/png;base64,") ? (
        <img src={thumbnail} alt="" loading="lazy" onError={() => setFailed(true)} />
      ) : (
        <Folder aria-hidden />
      )}
    </span>
  );
}

export function Projects({ close, openFile, current, changed, welcome, engine, drop, beforeLeave, sessions }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [home, setHome] = useState<Home>();
  const [mode, setMode] = useState<"new" | "folder" | null>(null);
  const [name, setName] = useState("");
  const [path, setPath] = useState("");
  const [clearing, setClearing] = useState(false);
  const [browse, setBrowse] = useState(false);
  const [over, setOver] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const node = dialog.current!;
    node.showModal();
    node.querySelector<HTMLButtonElement>(".projects-actions button")?.focus();
    return () => node.close();
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    api<Home>("recent", undefined, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setHome(data);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [retry]);
  useEffect(() => {
    if (mode) input.current?.focus();
  }, [mode]);

  function dismiss() {
    if (busy) return;
    dialog.current?.close();
    close();
  }
  async function run(label: string, operation: () => Promise<void>) {
    if (busy) return;
    setError("");
    setBusy(label);
    try {
      await operation();
      setClearing(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy("");
    }
  }
  function open(data: Parameters<typeof switchProject>[0]) {
    if (!beforeLeave()) return;
    void run("Opening project…", () => switchProject(data));
  }
  function editRecent(data: { id: string; pinned: boolean } | { remove: string }) {
    void run("Updating recent projects…", async () => setHome(await api<Home>("recent", data)));
  }
  function savePrefs(data: Partial<Prefs>) {
    if (!home || busy) return;
    setHome({ ...home, prefs: { ...home.prefs, ...data } });
    void run("Saving preferences…", async () => {
      try {
        const prefs = await api<Prefs>("prefs", data);
        setHome({ ...home, prefs });
        changed(prefs);
      } catch (e) {
        setHome(home);
        throw e;
      }
    });
  }
  function toggle(next: "new" | "folder") {
    setBrowse(false);
    setMode(mode === next ? null : next);
    setClearing(false);
    if (home) setError("");
  }
  const creating = mode === "new";
  const entry = (creating ? name : path).trim();
  const disabled = Boolean(busy);

  return (
    <dialog
      className={"projects-dialog" + (over ? " projects-drop" : "")}
      onDragOver={(e) => {
        e.preventDefault();
        e.stopPropagation();
        setOver(true);
      }}
      onDragLeave={(e) => {
        e.stopPropagation();
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        e.stopPropagation();
        setOver(false);
        if (!disabled && e.dataTransfer.files[0]) {
          dismiss();
          drop(e.dataTransfer.files[0]);
        }
      }}
      ref={dialog}
      aria-labelledby="projects-heading"
      onCancel={(event) => {
        event.preventDefault();
        dismiss();
      }}
    >
      <div className="projects-heading">
        <div>
          <h2 id="projects-heading">Projects</h2>
          {welcome && <span className="home-caption">CAD For AI · Local engine {engine}</span>}
          {current && (
            <p>
              Current project <ProjectPath path={current} />
            </p>
          )}
        </div>
        {!disabled && sessions}
        <button aria-label="Close projects" title="Close projects" onClick={dismiss} disabled={disabled}>
          <X aria-hidden />
        </button>
      </div>
      {error && (
        <div role="alert" className="projects-error">
          <CircleAlert aria-hidden />
          <span>{error}</span>
          {!home && (
            <button
              onClick={() => {
                setError("");
                setRetry(retry + 1);
              }}
            >
              Retry
            </button>
          )}
        </div>
      )}
      <div className="projects-content">
        {welcome && (
          <div className="home-welcome">
            <h3>Open a design or start a project</h3>
            <p>
              Drop a CAD file here to inspect it. Your files stay local. Bring your own AI when you want help
              designing.
            </p>
          </div>
        )}
        <div className="projects-actions">
          <button className="primary" aria-expanded={creating} disabled={disabled} onClick={() => toggle("new")}>
            <FolderPlus aria-hidden /> New project
          </button>
          <button aria-expanded={mode === "folder"} disabled={disabled} onClick={() => toggle("folder")}>
            <FolderOpen aria-hidden /> Open folder
          </button>
          <button
            disabled={disabled}
            onClick={() => {
              dismiss();
              openFile();
            }}
          >
            <FileBox aria-hidden /> Open file
          </button>
          <button disabled={disabled} onClick={() => open({ newSample: true })}>
            <Boxes aria-hidden /> Try the sample project
          </button>
        </div>
        {mode && (
          <form
            className="projects-form"
            onSubmit={(event) => {
              event.preventDefault();
              if (entry && !disabled) open(creating ? { new: entry } : { path: entry });
            }}
          >
            <label htmlFor="project-entry">{creating ? "Project name" : "Folder path"}</label>
            <div>
              <input
                ref={input}
                id="project-entry"
                required
                autoComplete="off"
                spellCheck={false}
                aria-describedby="project-location"
                placeholder={creating ? "Name your project" : "Paste an absolute path"}
                value={creating ? name : path}
                onChange={(event) => (creating ? setName : setPath)(event.target.value)}
                disabled={disabled}
              />
              <button type="submit" className="primary" disabled={!entry || disabled}>
                {creating ? "Create project" : "Open project"}
              </button>
              {!creating && (
                <button
                  type="button"
                  aria-expanded={browse}
                  disabled={disabled}
                  onClick={() => setBrowse(!browse)}
                >
                  <Folder /> {browse ? "Close browser" : "Browse"}
                </button>
              )}
            </div>
            <p id="project-location">
              {creating ? (
                home ? (
                  <>
                    New projects are saved in <bdi>{home.projectsDir}</bdi>
                  </>
                ) : (
                  "Choose a name for the new folder."
                )
              ) : (
                "Use the full path to a project folder on this computer."
              )}
            </p>
            {browse && !creating && (
              <FolderPicker
                start={entry || current}
                disabled={disabled}
                select={(folder) => open({ path: folder })}
                preview={(file) => open({ file })}
              />
            )}
          </form>
        )}
        <div role="status" className="projects-status">
          {busy || (!home && !error ? "Loading recent projects…" : "")}
        </div>
        {home && (
          <>
            <div className="projects-list-heading">
              <h3>Recent projects</h3>
              {!!home.items.length && !clearing && (
                <button disabled={disabled} onClick={() => setClearing(true)}>
                  Clear recents
                </button>
              )}
            </div>
            {clearing && (
              <div className="projects-clear">
                <p>Clear recents, including pinned projects and previews? Your files will stay on disk.</p>
                <div>
                  <button disabled={disabled} onClick={() => setClearing(false)}>
                    Cancel
                  </button>
                  <button disabled={disabled} onClick={() => editRecent({ remove: "all" })}>
                    Clear list
                  </button>
                </div>
              </div>
            )}
            {home.items.length ? (
              <ul className="projects-recent" aria-label="Recent projects">
                {home.items.map((item) => {
                  const pin = (item.pinned ? "Unpin " : "Pin ") + item.name;
                  const remove = "Remove " + item.name + " from recents";
                  const active = item.path === current;
                  const pathId = "project-path-" + item.id;
                  const statusId = "project-status-" + item.id;
                  return (
                    <li key={item.id}>
                      <div className="projects-card">
                        <button
                          className="projects-open"
                          aria-label={"Open " + item.name}
                          aria-describedby={pathId + " " + statusId}
                          aria-current={active ? "true" : undefined}
                          title={item.path}
                          disabled={disabled || !item.available}
                          onClick={() => open({ recent: item.id })}
                        >
                          <Preview thumbnail={item.thumbnail} />
                        </button>
                        <span className="projects-caption">
                          <strong>{item.name}</strong>
                          <ProjectPath path={item.path} id={pathId} />
                          {item.available ? (
                            <span id={statusId}>
                              {active && "Current · "}
                              {lastOpened(item.time)}
                            </span>
                          ) : (
                            <span id={statusId} className="projects-missing">
                              Folder unavailable
                            </span>
                          )}
                        </span>
                      </div>
                      <div className="projects-tools">
                        <button
                          aria-label={pin}
                          aria-describedby={pathId}
                          title={pin}
                          aria-pressed={item.pinned}
                          disabled={disabled}
                          onClick={() => editRecent({ id: item.id, pinned: !item.pinned })}
                        >
                          {item.pinned ? <PinOff aria-hidden /> : <Pin aria-hidden />}
                        </button>
                        <button
                          aria-label={remove}
                          aria-describedby={pathId}
                          title={remove}
                          disabled={disabled}
                          onClick={() => editRecent({ remove: item.id })}
                        >
                          <X aria-hidden />
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <div className="projects-empty">
                <FolderOpen aria-hidden />
                <p>Projects you open will appear here.</p>
              </div>
            )}
          </>
        )}
      </div>
      {home && (
        <div className="projects-prefs">
          <label>
            <Monitor aria-hidden /> Theme
            <select
              aria-label="Theme"
              value={home.prefs.theme}
              disabled={disabled}
              onChange={(event) => savePrefs({ theme: event.target.value as Prefs["theme"] })}
            >
              <option value="system">System</option>
              <option value="light">Light</option>
              <option value="dark">Dark</option>
            </select>
          </label>
          <label>
            <Keyboard aria-hidden /> Single-key shortcuts
            <input
              type="checkbox"
              aria-label="Single-key shortcuts"
              checked={home.prefs.shortcuts}
              disabled={disabled}
              onChange={(event) => savePrefs({ shortcuts: event.target.checked })}
            />
          </label>
        </div>
      )}
    </dialog>
  );
}

export function NewProjectCopy({ file, hash }: { file: string; hash: string }) {
  const [name, setName] = useState("");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (!open)
    return (
      <button className="subtle" onClick={() => setOpen(true)}>
        <FolderPlus />
        Copy into a new project
      </button>
    );
  return (
    <form
      className="save-version"
      onSubmit={(event) => {
        event.preventDefault();
        if (busy || !name.trim()) return;
        setBusy(true);
        setError("");
        void switchProject({ new: name.trim(), copy: file, expected: hash }).catch((e) => {
          setError(e.message);
          setBusy(false);
        });
      }}
    >
      <label>
        New project name
        <input
          required
          autoFocus
          value={name}
          onChange={(e) => setName(e.target.value)}
          disabled={busy}
          maxLength={80}
        />
      </label>
      <p>
        Save the displayed geometry as <b>part</b> in a new project. Your original stays unchanged.
      </p>
      {error && <p role="alert">{error}</p>}
      <button className="primary" type="submit" disabled={!name.trim() || busy}>
        {busy ? "Copying…" : "Create and open"}
      </button>
      <button type="button" disabled={busy} onClick={() => setOpen(false)}>
        Cancel
      </button>
    </form>
  );
}

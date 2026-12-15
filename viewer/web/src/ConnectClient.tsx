import { useState, useRef, useEffect } from "react";
import { Copy, History, Plug, ShieldCheck, X } from "lucide-react";
import { api, diagnostics } from "./api/client";
import "./ConnectClient.css";

type Target = { id: string; label: string; format: string; target: string };
type App = {
  id: string;
  method: "manual" | "cli" | "json" | "toml";
  installed: boolean;
  entry_state: "missing" | "managed" | "different" | "foreign" | "unknown" | "unavailable";
  restart: string;
};
type Change = "add" | "remove" | "restore";
type Backup = { backup: string; time: number; action: Change | "restore-file" };
const priorAction = { add: "setup", remove: "removal", restore: "restore", "restore-file": "file restore" };
const label = (item: Backup) =>
  "Before " + priorAction[item.action] + " · " + new Date(item.time * 1000).toLocaleString();
type Plan = App & {
  action: Change;
  change: "add" | "replace" | "remove" | "unchanged" | "manual" | "cli";
  web_allowed: boolean;
  path: string;
  revision: string;
  backup?: string;
  settings?: string;
};
type Connection = {
  targets: Target[];
  clients: { client: string; state: string }[];
  mcp_installed: boolean;
  fix?: string;
  canManage?: boolean;
  apps?: App[];
};
export function ConnectClient() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [data, setData] = useState<Connection>();
  const [client, setClient] = useState("");
  const [config, setConfig] = useState("");
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const [report, setReport] = useState("");
  const [pending, setPending] = useState(false);
  const [plan, setPlan] = useState<Plan>();
  const [receipt, setReceipt] = useState("");
  const [backups, setBackups] = useState<Backup[]>();
  const [selected, setSelected] = useState("");
  const prior = backups?.find((row) => row.backup === selected);
  const reviewPanel = useRef<HTMLDivElement>(null);
  const revision = useRef(0);
  const target = data?.targets.find((t) => t.id === client);
  const app = data?.apps?.find((a) => a.id === client);
  const status = data?.clients.find((t) => t.client === client)?.state;
  const editable = data?.canManage && app?.installed && (app.method === "json" || app.method === "toml");
  const route = "connect/" + encodeURIComponent(client);
  const load = async () => {
    const request = ++revision.current;
    try {
      setError("");
      setPlan(undefined);
      setBackups(undefined);
      setSelected("");
      const next = await api<Connection>("connect");
      if (request === revision.current) setData(next);
    } catch (e) {
      if (request === revision.current) setError((e as Error).message);
    }
  };
  async function history() {
    if (pending) return;
    if (backups) {
      setBackups(undefined);
      setSelected("");
      return;
    }
    setPending(true);
    setError("");
    const request = ++revision.current;
    try {
      const result = await api<{ client: string; backups: Backup[] }>(route, { action: "backups" });
      if (request === revision.current && result.client === client) {
        setBackups(result.backups);
        setSelected(result.backups[0]?.backup ?? "");
      }
    } catch (e) {
      if (request === revision.current) setError((e as Error).message);
    } finally {
      if (request === revision.current) setPending(false);
    }
  }
  useEffect(() => {
    if (plan || backups || receipt) reviewPanel.current?.scrollIntoView({ block: "nearest" });
  }, [plan, backups, receipt]);
  async function review(change: Change) {
    if (pending || (change === "restore" && !prior)) return;
    setPending(true);
    setReceipt("");
    setError("");
    const request = ++revision.current;
    try {
      const backup = change === "restore" ? prior?.backup : undefined;
      const proposed = await api<Plan>(route, { action: "plan", change, backup });
      if (
        request === revision.current &&
        proposed.id === client &&
        proposed.action === change &&
        (change !== "restore" || proposed.backup === backup)
      )
        setPlan(proposed);
    } catch (e) {
      if (request === revision.current) setError((e as Error).message);
    } finally {
      if (request === revision.current) setPending(false);
    }
  }
  async function apply() {
    if (!plan?.web_allowed || pending || plan.id !== client) return;
    setPending(true);
    setError("");
    const request = ++revision.current;
    try {
      const reply = await api<{ backup?: string; restart: string }>(route, {
        action: plan.action,
        revision: plan.revision,
        backup: plan.action === "restore" ? plan.backup : undefined,
      });
      if (request !== revision.current) return;
      const message =
        plan.action === "restore"
          ? "Previous connection state restored. "
          : plan.action === "add"
            ? "Settings saved. "
            : "Connection removed. ";
      setReceipt(message + reply.restart);
      setPending(false);
      await load();
    } catch (e) {
      if (request !== revision.current) return;
      setPending(false);
      setPlan(undefined);
      setError((e as Error).message);
    }
  }
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(config);
      setCopied(true);
    } catch {
      setError("Clipboard unavailable. Select the settings text and copy it manually.");
    }
  };
  useEffect(() => {
    setConfig("");
    setCopied(false);
    setError("");
    if (!client) return;
    const ctrl = new AbortController();
    api<{ settings: string }>("connect/" + encodeURIComponent(client), { action: "preview" }, ctrl.signal)
      .then((d) => {
        if (!ctrl.signal.aborted) setConfig(d.settings);
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(e.message);
      });
    return () => ctrl.abort();
  }, [client]);
  return (
    <>
      <button
        className="subtle"
        onClick={() => {
          dialog.current?.showModal();
          void load();
        }}
      >
        <Plug />
        Connect an AI
      </button>
      <dialog
        ref={dialog}
        className="connect-dialog connect-client"
        aria-label="Connect an AI"
        onClose={() => {
          revision.current++;
          setPlan(undefined);
          setBackups(undefined);
          setSelected("");
          setData(undefined);
          setReceipt("");
          setPending(false);
          setClient("");
          setConfig("");
          setError("");
          setReport("");
        }}
      >
        <div className="panel-title">
          <h2>Connect an AI</h2>
          <button aria-label="Close connection guide" onClick={() => dialog.current?.close()}>
            <X />
          </button>
        </div>
        <div className="dialog-content">
          <p>
            Choose the app that will start your local CAD tools. You can review settings before making a
            change.
          </p>
          {data && (
            <>
              {!data.mcp_installed && <p className="warning">{data.fix}</p>}
              <label>
                AI client
                <select
                  aria-label="AI client"
                  value={client}
                  disabled={pending}
                  onChange={(e) => {
                    setClient(e.target.value);
                    setPlan(undefined);
                    setBackups(undefined);
                    setSelected("");
                    setReceipt("");
                    setReport("");
                  }}
                >
                  <option value="">Choose a client</option>
                  {[...data.targets]
                    .sort(
                      (a, b) =>
                        Number(data.apps?.find((c) => c.id === b.id)?.installed ?? false) -
                        Number(data.apps?.find((c) => c.id === a.id)?.installed ?? false),
                    )
                    .map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.label}
                      </option>
                    ))}
                </select>
              </label>
              {target && (
                <>
                  <div className="app-check">
                    <span role="status">
                      {status === "connected"
                        ? "Recent MCP activity"
                        : status === "waiting"
                          ? "Server started, waiting for a request"
                          : status === "restart"
                            ? "Restart the client to apply settings"
                            : "No recent MCP activity"}
                    </span>
                    <button disabled={pending} onClick={load}>
                      Check again
                    </button>
                  </div>
                  {app && (
                    <div className="connect-review" ref={reviewPanel}>
                      <strong>
                        {app.entry_state === "unavailable"
                          ? "Settings need attention"
                          : app.method === "manual"
                            ? "Manual setup"
                            : !app.installed
                              ? "Client settings not found"
                              : app.method === "cli"
                                ? "Manage in Claude Code"
                                : app.entry_state === "managed"
                                  ? "CAD_For_AI entry found"
                                  : app.entry_state === "foreign"
                                    ? "An unfamiliar entry uses this name"
                                    : app.entry_state === "different"
                                      ? "CAD_For_AI settings differ"
                                      : "Ready to set up"}
                      </strong>
                      {client === "claude-desktop" && (
                        <p>
                          For a desktop extension, run <code>cadforai connect bundle claude-desktop</code>.
                          For file changes, first quit Claude Desktop.
                        </p>
                      )}
                      {app.method === "cli" && app.installed && (
                        <p>
                          Run <code>cadforai connect add claude-code</code> in a terminal to use the client’s
                          own setup command.
                        </p>
                      )}
                      {(app.entry_state === "unavailable" || app.entry_state === "foreign") && (
                        <p>Review the existing file in your client. The viewer will leave it unchanged.</p>
                      )}
                      {!app.installed && app.method !== "manual" && app.entry_state !== "unavailable" && (
                        <p>Start the app once, then check again. You can also copy the settings below.</p>
                      )}
                      {editable && app.entry_state !== "foreign" && !plan && (
                        <div className="connect-buttons">
                          {app.entry_state !== "managed" && data.mcp_installed && (
                            <button className="primary" disabled={pending} onClick={() => review("add")}>
                              Review setup
                            </button>
                          )}
                          {app.entry_state !== "missing" && (
                            <button
                              className="connect-remove"
                              disabled={pending}
                              onClick={() => review("remove")}
                            >
                              Review removal
                            </button>
                          )}
                          <button disabled={pending} aria-expanded={!!backups} onClick={history}>
                            <History aria-hidden />
                            {backups ? "Hide backups" : "Previous connections"}
                          </button>
                        </div>
                      )}
                      {editable && app.entry_state !== "foreign" && backups && !plan && (
                        <div className="connect-history">
                          {prior ? (
                            <>
                              <label>
                                Previous connection
                                <select
                                  aria-label="Connection backup"
                                  aria-describedby="connection-time"
                                  disabled={pending}
                                  value={selected}
                                  onChange={(event) => setSelected(event.target.value)}
                                >
                                  {backups.map((row, i) => (
                                    <option key={row.backup} value={row.backup} title={label(row)}>
                                      {i + 1}. Before {priorAction[row.action]}
                                    </option>
                                  ))}
                                </select>
                              </label>
                              <p id="connection-time" aria-live="polite">
                                {new Date(prior.time * 1000).toLocaleString()}
                              </p>
                              <p>
                                Only the CAD_For_AI entry can change. Other client settings stay in place.
                              </p>
                              <button
                                disabled={pending}
                                className="primary"
                                onClick={() => review("restore")}
                              >
                                Review restore
                              </button>
                            </>
                          ) : (
                            <p role="status">
                              No saved connections yet. Changes made here create private backups.
                            </p>
                          )}
                        </div>
                      )}
                      {plan && (
                        <div className="connect-plan">
                          {plan.action === "restore" && prior && (
                            <p>
                              <strong>{label(prior)}</strong>
                            </p>
                          )}
                          <p>
                            {plan.change === "remove"
                              ? "Remove"
                              : plan.change === "unchanged"
                                ? "Keep"
                                : plan.action === "restore"
                                  ? "Restore"
                                  : "Write"}{" "}
                            the <code>cad-for-ai</code> entry in
                          </p>
                          <code className="connect-path">{plan.path}</code>
                          {plan.web_allowed ? (
                            <>
                              <p>A private backup is saved first. Other server entries are preserved.</p>
                              {plan.settings && (
                                <>
                                  <div className="connect-policy">
                                    <ShieldCheck aria-hidden /> Scripts and project plugins off
                                  </div>
                                  <pre aria-label="Proposed settings">{plan.settings}</pre>
                                </>
                              )}
                            </>
                          ) : (
                            <p>
                              {plan.change === "unchanged"
                                ? "No change needed."
                                : plan.action === "restore"
                                  ? "This backup needs terminal review. Custom commands and permissions stay outside the viewer."
                                  : "This change needs terminal review. Use the connection guide below."}
                            </p>
                          )}
                          <div className="connect-buttons">
                            {plan.web_allowed && (
                              <button className="primary" disabled={pending} onClick={apply}>
                                {plan.change === "remove"
                                  ? "Remove connection"
                                  : plan.action === "restore"
                                    ? "Restore connection"
                                    : "Save connection"}
                              </button>
                            )}
                            <button disabled={pending} onClick={() => setPlan(undefined)}>
                              Cancel review
                            </button>
                          </div>
                        </div>
                      )}
                      {receipt && (
                        <p role="status">
                          {receipt} Choose <b>Previous connections</b> to review an earlier setup.
                        </p>
                      )}
                    </div>
                  )}
                  {error && (
                    <p role="alert" className="warning">
                      {error}
                    </p>
                  )}
                  <h3>Manual setup</h3>
                  <p>
                    Merge this {target.format.toUpperCase()} fragment into <b>{target.target}</b>. Preserve
                    any other server entries. The command contains a local path. Keep it private.
                  </p>
                  {config && (
                    <>
                      <textarea aria-label="Client settings" readOnly spellCheck={false} value={config} />
                      <button className="primary" onClick={copy}>
                        <Copy />
                        {copied ? "Copied settings" : "Copy settings"}
                      </button>
                    </>
                  )}
                  <p>
                    Restart the client’s MCP server. Ask it to run <b>cad_show</b> for the workspace and
                    confirm the current folder before editing.
                  </p>
                  <p>
                    Read the full setup guide with <b>cadforai docs connect</b>. Your client controls which
                    inputs and results go to its AI provider.
                  </p>
                </>
              )}
            </>
          )}
          {error && !target && (
            <p role="alert" className="warning">
              {error}
            </p>
          )}
          <button
            className="subtle"
            onClick={() =>
              report
                ? setReport("")
                : diagnostics()
                    .then(setReport)
                    .catch((e) => setError(e.message))
            }
          >
            {report ? "Hide diagnostics" : "Show diagnostics"}
          </button>
          {report && <pre>{report}</pre>}
        </div>
      </dialog>
    </>
  );
}

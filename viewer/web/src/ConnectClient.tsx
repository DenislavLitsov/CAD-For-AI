import { useState, useRef, useEffect } from "react";
import { Copy, Plug, X } from "lucide-react";
import { api, diagnostics } from "./api/client";

type Target = { id: string; label: string; format: string; target: string };
type Connection = {
  targets: Target[];
  clients: { client: string; state: string }[];
  mcp_installed: boolean;
  fix?: string;
};
export function ConnectClient() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [data, setData] = useState<Connection>();
  const [client, setClient] = useState("");
  const [config, setConfig] = useState("");
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const [report, setReport] = useState("");
  const target = data?.targets.find((t) => t.id === client);
  const status = data?.clients.find((t) => t.client === client)?.state;
  const load = async () => {
    try {
      setError("");
      setData(await api<Connection>("connect"));
    } catch (e) {
      setError((e as Error).message);
    }
  };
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
        className="connect-dialog"
        aria-label="Connect an AI"
        onClose={() => {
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
            Choose the app that will start the local CAD tools. The viewer can show the settings and check
            activity. It leaves your app configuration unchanged.
          </p>
          {data && (
            <>
              {!data.mcp_installed && <p className="warning">{data.fix}</p>}
              <label>
                AI client
                <select aria-label="AI client" value={client} onChange={(e) => setClient(e.target.value)}>
                  <option value="">Choose a client</option>
                  {data.targets.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </label>
              {target && (
                <>
                  <p>
                    Merge this {target.format.toUpperCase()} fragment into <b>{target.target}</b>. Preserve any
                    other server entries. The command contains a local path. Keep it private.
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
                    Restart the client’s MCP server. Ask it to run <b>cad_show</b> for the workspace and confirm
                    the current folder before editing.
                  </p>
                  <div className="app-check">
                    <span role="status">
                      {status === "connected"
                        ? "Recent MCP activity"
                        : status === "waiting"
                          ? "Server started, waiting for a request"
                          : "No recent MCP activity"}
                    </span>
                    <button onClick={load}>Check again</button>
                  </div>
                  <p>
                    Read the full setup guide with <b>cadforai docs connect</b>. Your client controls which inputs
                    and results go to its AI provider.
                  </p>
                </>
              )}
            </>
          )}
          {error && (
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

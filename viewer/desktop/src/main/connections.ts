/** Native setup belongs to the packaged Projects page. The CAD page cannot invoke these actions. */
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { isAbsolute, basename, normalize } from "node:path";
import { lstatSync, realpathSync } from "node:fs";
import { clipboard, dialog, shell } from "electron";
import { environment } from "./engine";
import { EngineError, mcpCheckError } from "./diagnostics";

const execute = promisify(execFile);
const names = new Map([
  ["claude-desktop", "Claude Desktop"],
  ["claude-code", "Claude Code"],
  ["codex", "Codex"],
  ["cursor", "Grok Build / Cursor"],
  ["vscode", "VS Code"],
  ["copilot-cli", "GitHub Copilot CLI"],
  ["gemini", "Gemini CLI"],
  ["generic", "Other local stdio client"],
]);

export const connectionActions = new Set([
  "ai-self-test",
  "ai-copy-test",
  "ai-managed",
  "ai-status",
  "ai-add",
  "ai-remove",
  "ai-scripts",
  "ai-copy",
  "ai-bundle",
  "ai-link",
]);

function safePath(value: unknown): value is string {
  return (
    typeof value === "string" &&
    isAbsolute(value) &&
    !/^[\\/]{2}/.test(value) &&
    !/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/.test(value) &&
    normalize(value) === value
  );
}

/** A file picker or a model attribute must never become part of the command line. */
export async function connectAction(action: string, client: string, cwd: string, current: () => string) {
  if (action === "ai-copy-test" || action === "ai-self-test") {
    if (client !== "") throw new EngineError("E_CLIENT_SETTINGS");
    if (action === "ai-copy-test") {
      clipboard.writeText(
        "Use CAD_For_AI through MCP. Discover the measurement tools, run measure.summary on fixture:cube " +
          "and return the operation, dimensions, volume and result ID. Read back data.volume_mm3 with " +
          "cad_show on that ID. Stop if the tool is unavailable. Leave project geometry and settings unchanged.",
      );
      return "Test request copied. Paste it into a new conversation in your AI client.";
    }
    const executable = current();
    try {
      const { stdout } = await execute(executable, ["connect", "self-test"], {
        cwd,
        env: environment(),
        shell: false,
        windowsHide: true,
        timeout: 125000,
        maxBuffer: 64 * 1024,
      });
      if (current() !== executable) throw new EngineError("E_CLIENT_REVIEW");
      const result = JSON.parse(stdout);
      if (
        result?.ok !== true ||
        result.step !== "complete" ||
        result.transport !== "stdio" ||
        !Number.isSafeInteger(result.tools) ||
        result.tools < 7 ||
        ((result.verified_tools !== undefined || result.pipeline !== undefined) &&
          (result.verified_tools !== 7 || result.pipeline !== "pass")) ||
        result.operation !== "measure.summary" ||
        result.watertight !== true ||
        result.volume_mm3 !== 1000 ||
        !Array.isArray(result.size_mm) ||
        result.size_mm.length !== 3 ||
        !result.size_mm.every((size: unknown) => size === 10) ||
        result.stored !== true
      )
        throw new EngineError("E_CLIENT_TEST");
      return (
        "Local MCP test passed. " +
        result.tools +
        " tools available. Cube 10 × 10 × 10 mm. Verified 1,000 mm³ from the saved result." +
        (result.verified_tools === 7 ? " All seven core tools and a checked pipeline passed." : "")
      );
    } catch (error) {
      if (error instanceof EngineError) throw error;
      if (current() !== executable) throw new EngineError("E_CLIENT_REVIEW");
      throw mcpCheckError(error);
    }
  }
  if (action === "ai-managed" && client === "") {
    try {
      const { stdout } = await execute(current(), ["connect", "detect"], {
        cwd,
        env: environment(),
        shell: false,
        windowsHide: true,
        timeout: 30000,
        maxBuffer: 512 * 1024,
      });
      const rows = JSON.parse(stdout);
      if (!Array.isArray(rows)) throw Error();
      const matches: string[] = [];
      const paths = new Set<string>();
      for (const row of rows) {
        if (
          row?.matches_launcher !== true ||
          !safePath(row.path) ||
          !names.has(row.client) ||
          paths.has(row.path)
        )
          continue;
        paths.add(row.path);
        matches.push(row.client);
      }
      return matches;
    } catch {
      throw new EngineError("E_CLIENT_SETTINGS");
    }
  }
  const name = names.get(client);
  if (!name || !connectionActions.has(action)) throw new EngineError("E_CLIENT_SETTINGS");
  const executable = current();
  async function invoke(verb: string, ...extra: string[]) {
    if (current() !== executable) throw new EngineError("E_CLIENT_REVIEW");
    try {
      const { stdout } = await execute(executable, ["connect", verb, client, ...extra], {
        cwd,
        env: environment(),
        shell: false,
        windowsHide: true,
        timeout: verb === "add" || verb === "remove" ? 110000 : 30000,
        maxBuffer: 512 * 1024,
      });
      if (verb === "setup") return stdout.trim();
      return JSON.parse(stdout);
    } catch (e) {
      // Engine messages can contain full settings or local paths. Forward only known recovery advice.
      let code: string | undefined;
      try {
        code = JSON.parse(String((e as { stdout?: string })?.stdout)).error?.code;
      } catch {
        /* no JSON reply */
      }
      if (code === "E_VIEW_CONFIRM")
        throw new EngineError(client === "claude-desktop" ? "E_CLIENT_OPEN" : "E_CLIENT_REVIEW");
      throw new EngineError("E_CLIENT_SETTINGS");
    }
  }
  async function approve(message: string, detail: string, button: string) {
    const answer = await dialog.showMessageBox({
      type: "question",
      message,
      detail,
      buttons: ["Cancel", button],
      cancelId: 0,
      defaultId: 0,
      noLink: true,
    });
    if (answer.response !== 1) return false;
    if (current() !== executable) throw new EngineError("E_CLIENT_REVIEW");
    return true;
  }
  const cancelled = "Cancelled. No changes were made.";
  if (action === "ai-status") {
    const [detected, activity] = await Promise.all([invoke("detect"), invoke("status")]);
    const entry = detected?.[0],
      row = activity?.clients?.[0];
    if (
      entry?.client !== client ||
      row?.client !== client ||
      !Array.isArray(row.sessions) ||
      !["connected", "waiting", "restart", "not_seen"].includes(row.state)
    )
      throw new EngineError("E_CLIENT_SETTINGS");
    const file = entry.method === "toml" || entry.method === "json";
    const recognized = file || entry.method === "cli";
    return {
      name,
      installed: entry.installed === true,
      method: file ? "file" : entry.method === "cli" ? "command" : "manual",
      path: safePath(entry.path) ? entry.path : "",
      entry: entry.entry_state,
      restart: entry.restart,
      state: row.state,
      ready: activity.mcp_installed === true,
      scripts: entry.scripts_enabled === true,
      editable:
        recognized &&
        entry.installed === true &&
        (entry.method === "cli" || entry.entry_state === "missing" || entry.matches_launcher === true),
      sessions: row.sessions.map(
        (session: { scripts?: boolean; mode?: string; viewer_folder?: boolean }) => ({
          scripts: session.scripts === true,
          folder:
            session.viewer_folder === true
              ? "here"
              : session.viewer_folder === false
                ? "elsewhere"
                : "unknown",
          mode: session.mode === "pinned" ? "pinned" : session.mode === "follow" ? "following" : "other",
        }),
      ),
    };
  }
  if (action === "ai-copy") {
    const text = await invoke("setup");
    if (!text || text.length > 65536) throw new EngineError("E_CLIENT_SETTINGS");
    clipboard.writeText(text);
    return "Settings copied. Merge just the CAD entry into your local client settings, then restart the client.";
  }
  if (action === "ai-bundle") {
    if (client !== "claude-desktop") throw new EngineError("E_CLIENT_SETTINGS");
    const plan = await invoke("bundle", "--dry-run");
    if (plan?.dry_run !== true || !safePath(plan.path) || basename(plan.path) !== "cad-for-ai.mcpb")
      throw new EngineError("E_CLIENT_SETTINGS");
    if (
      !(await approve(
        "Open the CAD extension in Claude Desktop?",
        "Create the local extension for this CAD installation and ask the operating system to open it. Review installation in Claude Desktop. Leave scripts off unless you reviewed the code.\n\n" +
          executable +
          "\n" +
          plan.path,
        "Create and open",
      ))
    )
      return cancelled;
    const bundle = await invoke("bundle");
    if (bundle?.path !== plan.path || bundle.dry_run !== false) throw new EngineError("E_CLIENT_REVIEW");
    try {
      const info = lstatSync(bundle.path);
      if (
        !info.isFile() ||
        info.nlink !== 1 ||
        realpathSync.native(bundle.path) !== bundle.path ||
        (await shell.openPath(bundle.path))
      )
        throw Error();
    } catch {
      throw new EngineError("E_CLIENT_OPEN");
    }
    return "Review Install in Claude Desktop, then start a new conversation and check the connection.";
  }
  const adding = action !== "ai-remove";
  const verb = adding ? "add" : "remove";
  const scripts = action === "ai-scripts";
  const flags = scripts ? ["--allow-scripts"] : [];
  const plan = await invoke(verb, "--dry-run", ...flags);
  if (plan?.client !== client || plan.action !== verb) throw new EngineError("E_CLIENT_SETTINGS");
  if (action === "ai-link") {
    const uri = plan.install_url;
    if (
      typeof uri !== "string" ||
      uri.length > 16384 ||
      !/^[\x21-\x7e]+$/.test(uri) ||
      !(
        (client === "cursor" &&
          uri.startsWith("cursor://anysphere.cursor-deeplink/mcp/install?name=cad-for-ai&config=")) ||
        (client === "vscode" && uri.startsWith("vscode:mcp/install?%7B"))
      )
    )
      throw new EngineError("E_CLIENT_SETTINGS");
    if (
      !(await approve(
        "Open setup in " + name + "?",
        "Your editor will review a local CAD server using this command. Avoid registering it twice.\n\n" +
          executable,
        "Open in editor",
      ))
    )
      return cancelled;
    try {
      await shell.openExternal(uri);
    } catch {
      throw new EngineError("E_CLIENT_OPEN");
    }
    return "Finish setup in the editor. After restarting its server choose Check connection.";
  }
  if (!plan.installed || !safePath(plan.path)) throw new EngineError("E_CLIENT_SETTINGS");
  const cli = client === "claude-code" && plan.method === "cli";
  if (!cli) {
    if (
      !["json", "toml"].includes(plan.method) ||
      !["missing", "managed", "different"].includes(plan.entry_state) ||
      (plan.entry_state !== "missing" && !plan.matches_launcher) ||
      !/^[a-f0-9]{64}$/.test(plan.revision)
    )
      throw new EngineError("E_CLIENT_REVIEW");
    if (plan.change === "unchanged")
      return adding
        ? "This connection already matches. Check the client after restart."
        : "No entry to remove.";
    if (!["add", "replace", "remove"].includes(plan.change)) throw new EngineError("E_CLIENT_REVIEW");
    flags.push("--expected-revision", plan.revision);
  }
  const title = !adding
    ? "Remove the CAD connection from " + name + "?"
    : scripts
      ? "Allow Python scripts in " + name + "?"
      : "Connect " + name + " with scripts off?";
  const detail = [
    cli
      ? "Claude Code will manage its own user entry."
      : "Only the cad-for-ai entry will change. A private settings backup is kept.",
    client === "vscode" || client === "copilot-cli" ? "This entry is shared by VS Code and Copilot CLI." : "",
    client === "claude-desktop" ? "Quit Claude Desktop completely before changing the file." : "",
    !adding
      ? "Existing CAD projects and unrelated settings stay in place."
      : scripts
        ? "Python design scripts can run code with your account permissions. Review all scripts first. Project plugins stay off."
        : "Python design scripts and project plugins stay off.",
    plan.path,
    adding ? plan.settings : "",
  ]
    .filter(Boolean)
    .join("\n\n");
  if (!(await approve(title, detail, adding ? (scripts ? "Allow scripts" : "Connect") : "Remove entry")))
    return cancelled;
  const result = await invoke(verb, ...flags, "--yes");
  if (result?.client !== client || result.action !== verb || typeof result.changed !== "boolean")
    throw new EngineError("E_CLIENT_SETTINGS");
  return (
    (result.changed ? (adding ? "Connection saved. " : "Connection removed. ") : "No change needed. ") +
    result.restart
  );
}

// Mock data for the prototype: projects on Home, the AI apps of Connect your AI and the
// live AI session. Everything here is simulated; the geometry in assets/ is real (built with the toolkit's kernel).

export const ENGINE = "0.1.0";

export const PROJECTS = [
  {
    id: "sample", name: "Sample", path: "~/CAD_For_AI/Sample", ago_s: 2 * 3600, by: "claude-desktop",
    models: [{ name: "bracket", kind: "brep", versions: [1, 2], latest: 2 }, { name: "plate", kind: "mesh", versions: [1], latest: 1 }],
    files: [{ path: "print/plate.stl", bytes: 30084, model: "plate" }],
    thumb: { model: "bracket", v: 2 },
  },
  {
    id: "foot", name: "Furniture foot", path: "~/CAD_For_AI/Furniture foot", ago_s: 26 * 3600, by: "claude-code",
    models: [{ name: "foot", kind: "mesh", versions: [1], latest: 1 }], files: [], thumb: { model: "foot", v: 1 },
  },
  {
    id: "hexbar", name: "Hex standoff", path: "~/CAD_For_AI/Hex standoff", ago_s: 3 * 86400, by: "codex",
    models: [{ name: "hexbar", kind: "mesh", versions: [1], latest: 1 }], files: [], thumb: { model: "hexbar", v: 1 },
  },
  {
    id: "sleeve", name: "Spacer sleeve", path: "~/Projects/garage/Spacer sleeve", ago_s: 6 * 86400, by: "cursor",
    models: [{ name: "sleeve", kind: "mesh", versions: [1], latest: 1 }], files: [], thumb: { model: "sleeve", v: 1 },
  },
  {
    id: "deskhook", name: "Desk hook", path: "~/CAD_For_AI/Desk hook", ago_s: 9 * 86400, by: null,
    models: [], files: [], thumb: null,
  },
];

export const LAUNCHER_WIN = "%LOCALAPPDATA%\\cadforai\\desktop\\launcher\\venv\\Scripts\\cadforai.exe";
export const APPS = [
  {
    id: "claude-desktop", label: "Claude Desktop", mono: "CD", installed: true, state: "connected",
    method: "Extension (.mcpb)", file: "none: Claude Desktop installs the extension itself",
    restart: "Claude Desktop shows its install dialog: check it and click Install.",
    fileRestart: "Quit Claude Desktop completely (tray icon, Quit), then open it again.",
    settingsFile: "%APPDATA%\\Claude\\claude_desktop_config.json",
    since: "Started the CAD engine 3 min ago",
    format: "mcpb",
    entry: { command: "<launcher>", args: ["serve", "mcp"], env: { CADFORAI_CLIENT: "claude-desktop", CADFORAI_START_DIR: "-", CADFORAI_ALLOW_SCRIPTS: "0" } },
  },
  {
    id: "claude-code", label: "Claude Code", mono: "CC", installed: true, state: "none",
    method: "claude mcp add (user scope)", file: "managed by the claude CLI",
    restart: "Start a new Claude Code session; /mcp then lists cad-for-ai.",
    format: "cli",
    command: "claude mcp add --env CADFORAI_CLIENT=claude-code --env CADFORAI_START_DIR=env:CLAUDE_PROJECT_DIR --env CADFORAI_ALLOW_SCRIPTS=0 --transport stdio --scope user cad-for-ai -- <launcher> serve mcp",
  },
  {
    id: "cursor", label: "Grok Build", formerly: "formerly Cursor", mono: "GB", installed: true, state: "waiting",
    method: "Settings file", file: "~/.cursor/mcp.json",
    restart: "Restart Grok Build.",
    format: "json",
    link: { label: "Install link", scheme: "cursor://anysphere.cursor-deeplink/mcp/install?name=cad-for-ai&config=..." },
    entry: { type: "stdio", command: "<launcher>", args: ["serve", "mcp"], env: { CADFORAI_CLIENT: "cursor", CADFORAI_START_DIR: "${workspaceFolder}", CADFORAI_ALLOW_SCRIPTS: "0" } },
  },
  {
    id: "vscode", label: "VS Code", formerly: "with GitHub Copilot, also Copilot CLI", mono: "VS", installed: true, state: "none",
    method: "Settings file", file: "~/.copilot/mcp-config.json",
    restart: "Reload VS Code; in Copilot CLI start a new session.",
    format: "json",
    link: { label: "Install in VS Code", scheme: "vscode:mcp/install?..." },
    entry: { type: "stdio", command: "<launcher>", args: ["serve", "mcp"], env: { CADFORAI_CLIENT: "vscode", CADFORAI_ALLOW_SCRIPTS: "0" }, tools: ["*"] },
  },
  {
    id: "codex", label: "Codex", formerly: "CLI, IDE extension and ChatGPT desktop", mono: "CX", installed: true, state: "none",
    method: "Settings file", file: "~/.codex/config.toml",
    restart: "ChatGPT desktop: Restart. IDE: Restart extension. CLI: start a new session.",
    format: "toml",
  },
];

export const CLIENT_LABEL = Object.fromEntries(APPS.map((a) => [a.id, a.label]));
export const CLIENT_MONO = Object.fromEntries(APPS.map((a) => [a.id, a.mono]));
CLIENT_LABEL.viewer = "Viewer";
CLIENT_MONO.viewer = "VW";

// Plain words of the ops seen in the demo.
export const OP_WORDS = {
  "viewer.notes": "Read notes",
  "viewer.selection": "Read selection",
  "part.fillet": "Round edges",
  "part.hole": "Make holes",
  "report.card": "Check the part",
  "fixture:bracket": "Sample bracket",
};

export const FINDING_DOCS = {
  FDM_OVERHANG: "Projected area of surfaces steeper than overhang_deg (registered by check.fdm). Overhangs above about 45 deg print with drooping or need supports.",
  INTENT_MIN_WALL: "A wall thinner than a min_wall intent asks for (example code: check.intent registers its own codes). Thin walls around bolt holes crack first.",
};

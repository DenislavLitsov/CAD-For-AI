import type { WebContents, Session } from "electron";

export const starting = "cadforai://shell/starting";
export const failed = "cadforai://shell/error";

export function allowed(source: string, origin: string | null): boolean {
  if (source === starting || source === failed) return true;
  if (!origin) return false;
  try {
    const url = new URL(source);
    return url.protocol === "http:" && url.origin === origin && !url.username && !url.password;
  } catch {
    return false;
  }
}

function statusPage(source: string): Response {
  if (source !== starting && source !== failed) return new Response(null, { status: 404 });
  const message =
    source === starting
      ? "<h1>Starting the CAD engine…</h1><progress aria-label='Starting'></progress>"
      : "<h1>Could not open this project</h1><p>Check the project path and the viewer installation. If the engine moved or changed, choose File → Choose Engine.</p><p>Choose File → Retry to reconnect, or open a different project.</p>";
  const html =
    "<!doctype html><html lang='en'><meta charset='utf-8'><title>CAD for AI</title>" +
    "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none';style-src 'unsafe-inline';base-uri 'none';form-action 'none'\">" +
    "<style>body{display:grid;place-items:center;min-height:90vh;font:16px system-ui;color:#17233b;background:#f3f5f8}" +
    "main{max-width:36rem;text-align:center}h1{font-size:1.4rem}progress{accent-color:#4352cd;animation:show 2s step-end}@keyframes show{0%{opacity:0}}</style>" +
    "<main>" +
    message +
    "</main></html>";
  return new Response(html, { headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });
}

export function guardSession(session: Session, origin: () => string | null) {
  session.protocol.handle("cadforai", (request) => statusPage(request.url));
  session.webRequest.onBeforeRequest((request, respond) => respond({ cancel: !allowed(request.url, origin()) }));
  session.on("will-download", (event) => event.preventDefault());
  const canWrite = (request: string, permission: string) =>
    permission === "clipboard-sanitized-write" && origin() !== null && request === origin();
  session.setPermissionCheckHandler((_contents, permission, source) => canWrite(source, permission));
  session.setPermissionRequestHandler((contents, permission, respond) => {
    const source = contents.getURL();
    respond(allowed(source, origin()) && canWrite(new URL(source).origin, permission));
  });
}

export function guardWindow(contents: WebContents) {
  // Only the main process can initiate a top-level load. Model data has no route to Node or IPC.
  contents.setWindowOpenHandler(() => ({ action: "deny" }));
  contents.on("will-frame-navigate", (event) => event.preventDefault());
  contents.on("will-redirect", (event) => event.preventDefault());
  contents.on("will-attach-webview", (event) => event.preventDefault());
}

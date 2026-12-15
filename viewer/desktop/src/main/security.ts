import type { WebContents, Session } from "electron";
import { diagnostic } from "./diagnostics";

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

function localBlob(source: string, origin: string | null): boolean {
  if (!origin) return false;
  const prefix = "blob:" + origin + "/";
  return source.startsWith(prefix) && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(source.slice(prefix.length));
}

export function isViewImage(source: string, origin: string | null, filename: string, mime: string): boolean {
  return filename === "cad-view.png" && mime === "image/png" && localBlob(source, origin);
}

export function downloadFormat(source: string, origin: string | null, filename: string, mime: string) {
  if (isViewImage(source, origin, filename, mime)) return { name: "PNG image", extension: "png" };
  if (!localBlob(source, origin) || !/^cad-[a-z0-9_-]{1,128}\.(stl|3mf|gcode)$/.test(filename)) return;
  if (filename.endsWith(".stl") && mime === "model/stl") return { name: "STL mesh", extension: "stl" };
  if (filename.endsWith(".3mf") && mime === "model/3mf") return { name: "3MF model", extension: "3mf" };
  if (filename.endsWith("-preview.gcode") && mime === "application/octet-stream")
    return { name: "G-code preview", extension: "gcode" };
}

function statusPage(source: string, issue: unknown): Response {
  if (source !== starting && source !== failed) return new Response(null, { status: 404 });
  // Only fixed, redacted diagnostic text is permitted in shell pages.
  const { code, msg, fix } = diagnostic(issue);
  const message =
    source === starting
      ? "<h1>Starting the CAD engine…</h1><progress aria-label='Starting'></progress>"
      : "<h1>" +
        msg +
        "</h1><p>" +
        fix +
        "</p><p>Use File → Check Engine for a local test, File → Choose Engine to pair, or File → Retry to reconnect.</p><code>" +
        code +
        "</code>";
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

export function guardSession(session: Session, origin: () => string | null, issue: () => unknown) {
  session.protocol.handle("cadforai", (request) => statusPage(request.url, issue()));
  session.webRequest.onBeforeRequest((request, respond) => respond({ cancel: !allowed(request.url, origin()) }));
  session.on("will-download", (event, item, contents) => {
    const format = downloadFormat(item.getURL(), origin(), item.getFilename(), item.getMimeType());
    if (
      !contents ||
      contents.isDestroyed() ||
      contents.getURL() !== origin() + "/" ||
      !format
    ) {
      event.preventDefault();
      return;
    }
    // Keep the native Save dialog. Model or project text can never supply a destination.
    item.setSaveDialogOptions({
      title: format.extension === "png" ? "Save model view" : "Save " + format.name,
      defaultPath: item.getFilename(),
      filters: [{ name: format.name, extensions: [format.extension] }],
    });
  });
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

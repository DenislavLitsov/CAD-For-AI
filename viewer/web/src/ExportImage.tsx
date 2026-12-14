import { useState } from "react";
import { Copy, Download } from "lucide-react";
import type { Stage } from "./viewport/scene";
import "./ExportImage.css";

type Status = { message: string; warning?: boolean };

async function copyImage(png: Promise<Blob>) {
  // Start the clipboard request during the click, even when PNG encoding takes a few frames.
  const item = new ClipboardItem({ "image/png": png });
  await navigator.clipboard.write([item]);
}

function downloadImage(blob: Blob) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  try {
    link.href = url;
    link.download = "cad-view.png";
    link.hidden = true;
    document.body.append(link);
    link.click();
  } finally {
    link.remove();
    // Give the browser time to consume the URL before releasing the full-resolution image.
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  }
}

export function ExportImage({ stage }: { stage: Stage }) {
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<Status>({ message: "" });

  async function exportView(copy: boolean) {
    if (busy) return;
    setBusy(true);
    setStatus({ message: "Preparing PNG…" });
    const unavailable = new Error();
    try {
      const png = stage.png().then((blob) => {
        if (!blob) throw unavailable;
        return blob;
      });
      if (copy) {
        await Promise.all([png, copyImage(png)]);
        setStatus({ message: "Image copied." });
      } else {
        downloadImage(await png);
        setStatus({ message: "PNG download started." });
      }
    } catch (error) {
      setStatus({
        warning: true,
        message:
          error === unavailable
            ? "Unable to capture the view. Show a model and check WebGL."
            : copy
              ? "Clipboard unavailable. Use Save PNG instead."
              : "Download unavailable. Try Copy image instead.",
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div role="group" aria-label="Export current view" className="export-image">
      <button type="button" disabled={busy} onClick={() => void exportView(true)}>
        <Copy aria-hidden="true" />
        Copy image
      </button>
      <button type="button" disabled={busy} onClick={() => void exportView(false)}>
        <Download aria-hidden="true" />
        Save PNG
      </button>
      <p role="status" aria-atomic="true" className={status.warning ? "warning" : undefined}>
        {status.message}
      </p>
    </div>
  );
}

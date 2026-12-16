import { useState, useEffect, useRef } from "react";
import { ChevronLeft, ChevronRight, X, Box } from "lucide-react";
import { type Saved, type Version } from "./api/client";
import { ThumbnailRenderer, type RevisionImage } from "./viewport/thumbnail";
import "./RevisionGallery.css";

const size = 6;
type GalleryProps = {
  initial: Saved;
  active?: number;
  latest?: Saved;
  pick: (version: Version) => boolean;
  close: () => void;
};
export function RevisionGallery({ initial, active, latest, pick, close }: GalleryProps) {
  const versions = initial.versions;
  const dialog = useRef<HTMLDialogElement>(null);
  const [page, setPage] = useState(() => {
    const index = versions.findIndex((row) => row.v === active);
    return index < 0 ? 0 : Math.floor((versions.length - 1 - index) / size);
  });
  const [images, setImages] = useState<Record<number, RevisionImage | null>>({});
  const [problem, setProblem] = useState("");
  useEffect(() => {
    const node = dialog.current!;
    node.showModal();
    return () => node.close();
  }, []);
  const start = Math.max(0, versions.length - (page + 1) * size);
  const end = versions.length - page * size;
  const rows = versions.slice(start, end).reverse();
  useEffect(() => {
    const controller = new AbortController();
    setImages({});
    setProblem("");
    let renderer: ThumbnailRenderer;
    try {
      renderer = new ThumbnailRenderer();
    } catch {
      setProblem("Previews need WebGL. Use the revision numbers to open a model.");
      setImages(Object.fromEntries(rows.map((row) => [row.v, null])));
      return;
    }
    void (async () => {
      for (const row of rows) {
        if (controller.signal.aborted) return;
        let image: RevisionImage | null | undefined;
        try {
          image = await renderer.render(initial.name, row, controller.signal);
        } catch {
          image = null;
        }
        if (controller.signal.aborted) return;
        setImages((existing) => ({ ...existing, [row.v]: image ?? null }));
      }
    })();
    return () => {
      controller.abort();
      renderer.close();
    };
  }, [page, initial]);
  const pages = Math.ceil(versions.length / size);
  const changed = latest?.versions.length !== versions.length || versions.some((version, i) =>
    latest.versions[i].v !== version.v || latest.versions[i].hash !== version.hash,
  );
  return (
    <dialog
      className="connect-dialog revision-gallery"
      aria-labelledby="gallery-title"
      ref={dialog}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
    >
      <div className="panel-title">
        <h2 id="gallery-title">Revision previews</h2>
        <button onClick={close} aria-label="Close revision previews">
          <X aria-hidden />
        </button>
      </div>
      <div className="gallery-body">
        <p>
          <bdi>{initial.name}</bdi> · Select a revision to pin it. Previews fit each model independently.
        </p>
        {changed && <p role="status">History changed. Reopen this list to see the latest revisions.</p>}
        {problem && <p role="alert">{problem}</p>}
        <div className="gallery-grid">
          {rows.map((version) => {
            const image = images[version.v];
            const available = latest?.versions.some(
              (row) => row.v === version.v && row.hash === version.hash,
            );
            return (
              <button
                key={version.v}
                disabled={!available}
                aria-current={active === version.v ? "true" : undefined}
                onClick={() => {
                  if (pick(version)) close();
                }}
              >
                <span className="revision-image">
                  {image ? (
                    <img alt="" src={image.image} />
                  ) : (
                    <>
                      <Box aria-hidden />
                      {image === null ? "Unavailable" : "Loading…"}
                    </>
                  )}
                </span>
                <span className="revision-caption">
                  <b>v{version.v}</b>
                  <span>{version.op?.split("@")[0] || version.kind}</span>
                  {image?.coarse && <small>Preview mesh</small>}
                  {!available && <small>Revision unavailable</small>}
                </span>
              </button>
            );
          })}
        </div>
      </div>
      {pages > 1 && (
        <div className="gallery-pages">
          <button aria-label="Newer revisions" disabled={!page} onClick={() => setPage(page - 1)}>
            <ChevronLeft aria-hidden /> Newer
          </button>
          <span role="status">
            {page + 1} / {pages}
          </span>
          <button aria-label="Older revisions" disabled={!start} onClick={() => setPage(page + 1)}>
            Older <ChevronRight aria-hidden />
          </button>
        </div>
      )}
    </dialog>
  );
}

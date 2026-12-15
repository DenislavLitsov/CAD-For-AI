import { useEffect, useRef, useState } from "react";
import { ArrowUp, Check, FileBox, Folder, FolderOpen, House } from "lucide-react";
import { api } from "./api/client";

type Entry = { name: string; path: string };
type Listing = {
  path: string;
  parent: string | null;
  projects: string | null;
  home: string;
  canOpen: boolean;
  folders: Entry[];
  files: (Entry & { bytes: number })[];
  more: boolean;
};

export function FolderPicker({
  start,
  select,
  preview,
  disabled,
}: {
  start: string;
  select: (path: string) => void;
  preview: (file: string) => void;
  disabled: boolean;
}) {
  const [folder, setFolder] = useState(start);
  const [listing, setListing] = useState<Listing>();
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const request = new AbortController();
    setLoading(true);
    setError("");
    setFilter("");
    api<Listing>("fs?path=" + encodeURIComponent(folder), undefined, request.signal)
      .then((data) => {
        if (request.signal.aborted) return;
        setListing(data);
        list.current?.scrollTo(0, 0);
      })
      .catch((e) => {
        if (!request.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!request.signal.aborted) setLoading(false);
      });
    return () => request.abort();
  }, [folder]);
  const matches = (entry: Entry) => entry.name.toLowerCase().includes(filter.toLowerCase());
  const folders = listing?.folders.filter(matches) ?? [];
  const files = listing?.files.filter(matches) ?? [];
  return (
    <fieldset className="folder-picker" disabled={disabled || loading}>
      <legend>Browse this computer</legend>
      <div className="folder-nav">
        <button type="button" disabled={!listing?.parent} onClick={() => setFolder(listing!.parent!)}>
          <ArrowUp /> Up
        </button>
        <button type="button" onClick={() => setFolder("")}>
          <House /> Home folder
        </button>
        {listing?.projects && (
          <button type="button" onClick={() => setFolder(listing.projects!)}>
            <FolderOpen /> My projects
          </button>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      {loading && <p role="status">Reading folder…</p>}
      {listing && (
        <>
          <p className="folder-location">{listing.path}</p>
          <input
            type="search"
            aria-label="Filter folders and models"
            placeholder="Filter folders and models"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") e.preventDefault();
            }}
          />
          <div className="folder-entries" ref={list}>
            {folders.map((item) => (
              <button type="button" key={item.path} onClick={() => setFolder(item.path)}>
                <Folder />
                <span>{item.name}</span>
              </button>
            ))}
            {files.map((item) => (
              <button
                type="button"
                key={item.path}
                aria-label={"Preview " + item.name}
                onClick={() => preview(item.path)}
              >
                <FileBox />
                <span>{item.name}</span>
                <small>{(item.bytes / 1048576).toLocaleString(undefined, { maximumFractionDigits: 2 })} MB</small>
              </button>
            ))}
            {!folders.length && !files.length && (
              <p>{filter ? "No matches in this folder." : "No subfolders or CAD files here."}</p>
            )}
            {listing.more && (
              <p>Showing the first 1,000 entries. Paste a path to go directly to another folder.</p>
            )}
          </div>
          {listing.canOpen ? (
            <button type="button" className="primary" onClick={() => select(listing.path)}>
              <Check /> Open this folder
            </button>
          ) : (
            <p>Choose a subfolder to open as a project.</p>
          )}
        </>
      )}
    </fieldset>
  );
}

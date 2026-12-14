import { useState } from "react";
import { api, type Source } from "./api/client";

type Props = {
  source: Source;
  hash: string;
  title: string;
  latest?: number;
  names: string[];
  saved: (name: string) => void;
};
export function SaveVersion({ source, hash, title, latest, names, saved }: Props) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const importing = "file" in source;
  const stem = title
    .split("/")
    .at(-1)!
    .replace(/\.[^.]*$/, "")
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, "_");
  const [name, setName] = useState((/^[a-z]/.test(stem) ? stem : "part_" + stem).slice(0, 64));
  if (!importing && (!latest || source.v === latest)) return null;
  const conflict = importing && names.includes(name);
  const valid = /^[a-z][a-z0-9_-]{0,63}$/.test(name) && !conflict;
  const action = importing ? "Save to project" : "Restore as new revision";
  if (!open)
    return (
      <button className="subtle" onClick={() => setOpen(true)}>
        {action}
      </button>
    );
  async function submit() {
    setBusy(true);
    setError("");
    try {
      const answer = await api<{ model: string }>(importing ? "import" : "restore", {
        ...source,
        name: importing ? name : title,
        expected: hash,
        latest,
      });
      saved(answer.model);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }
  return (
    <form
      className="save-version"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy && valid) void submit();
      }}
    >
      {importing ? (
        <>
          <label>
            New model name
            <input
              autoFocus
              autoComplete="off"
              maxLength={64}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <p>
            {conflict
              ? "Choose a name that hasn’t been used."
              : !valid
                ? "Start with a lowercase letter. Use lowercase letters, digits, hyphens and underscores."
                : "Save the displayed geometry in mm. Check scale first. The original file stays unchanged."}
          </p>
        </>
      ) : (
        <p>
          Make v{source.v} the latest geometry for {title}? This keeps all earlier revisions, including v{latest}.
        </p>
      )}
      {error && (
        <p role="alert" className="warning">
          {error}
        </p>
      )}
      <button className="primary" type="submit" disabled={!valid || busy}>
        {busy ? "Saving…" : importing ? "Save model" : "Restore revision"}
      </button>
      <button
        type="button"
        disabled={busy}
        onClick={() => {
          setOpen(false);
          setError("");
        }}
      >
        Cancel
      </button>
    </form>
  );
}

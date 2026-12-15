import { useMemo, useState } from "react";
import { Copy, Focus, MousePointer2 } from "lucide-react";
import { records, type Face, type Selection, type Index, type Vec } from "./api/client";
import "./Review.css";

const selectionSuffix = "(selected in the CAD_For_AI viewer)";
const notesSuffix =
  "(notes in the CAD_For_AI viewer). Read viewer.notes, then use ids to check the full conversation and pinned version. " +
  "Use the latest rev as base_rev for replies. If the note changes, read it again before answering.";
type CopyProps = { copy: (text: string) => void };
const starters = [
  "Make a wall hook for one 4 mm screw: 40 mm tall, 20 mm wide, the hook 15 mm deep. Check that it prints without supports.",
  "Make a box 80 x 50 x 30 mm with 2 mm walls and a lid that fits.",
  "Make a phone stand that holds a phone at 60 degrees, 70 mm wide.",
];

export function StarterPrompts({ copy }: CopyProps) {
  return (
    <section className="review-block">
      <h3>Ready when your AI is</h3>
      <p>Copy a starter prompt into your connected AI. Save the model in this project to see it here.</p>
      {starters.map((text) => (
        <button key={text} onClick={() => copy(text)}>
          <Copy />
          {text}
        </button>
      ))}
    </section>
  );
}

function suggestions(item?: Selection) {
  if (!item)
    return ["Check this model for 3D printing", "Measure the overall dimensions", "Estimate the mass in PLA"];
  if (item.kind === "edge")
    return ["Round this edge with a 2 mm fillet", "Measure this edge", "Which faces share this edge?"];
  if (item.kind === "part")
    return [
      "Check this part for 3D printing",
      "Measure the gap to its nearest neighbor",
      "What does this part weigh?",
    ];
  if (item.kind === "point" || item.kind === "vertex")
    return ["Identify this point", "Measure from the origin to this point", "Check the thickness here"];
  if (item.type === "cylinder")
    return ["Measure this diameter", "Would an M3 screw fit here?", "Increase this diameter by 0.2 mm"];
  return [
    "Measure this face",
    "Is the wall behind this face thick enough to print?",
    "Move this face 1 mm outward",
  ];
}

export function AskAI({
  item,
  model,
  copy,
  notes = false,
  client,
  read,
}: CopyProps & {
  item?: Selection;
  model?: string;
  notes?: boolean;
  client?: string;
  read?: string;
}) {
  const [custom, setCustom] = useState("");
  function compose(text: string) {
    const ref = item?.ref && model ? model + "::" + item.ref : model;
    const target = ref && !notes ? " Use " + ref + "." : "";
    copy(text.trim() + target + " " + (notes ? notesSuffix : selectionSuffix));
  }
  return (
    <details className="review-block">
      <summary>
        Ask your AI
        {read && (
          <small className="read-receipt" role="status">
            {read}
          </small>
        )}
      </summary>
      <p>Choose a prompt to copy, then paste it into {client || "your AI client"}.</p>
      {(notes
        ? ["Review my open notes", "Address my open notes and reply with the checks you ran"]
        : suggestions(item)
      ).map((text) => (
        <button key={text} onClick={() => compose(text)}>
          <Copy />
          {text}
        </button>
      ))}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (custom.trim()) compose(custom);
        }}
      >
        <textarea
          aria-label="Custom AI prompt"
          maxLength={2000}
          value={custom}
          onChange={(e) => setCustom(e.target.value)}
          placeholder="What should change?"
        />
        <button type="submit" disabled={!custom.trim()}>
          <Copy />
          Copy prompt
        </button>
      </form>
    </details>
  );
}

export function Faces({
  index,
  active,
  choose,
  focus,
}: {
  index: Index;
  active?: string;
  choose: (ref: string) => void;
  focus: (ref: string) => void;
}) {
  const [term, setTerm] = useState("");
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState(false);
  const rows = useMemo(() => {
    if (!open) return [];
    const query = term.trim().toLowerCase();
    return records<Face>(index.faces).filter(
      (face) => face.name && (!query || [face.name, face.type].join(" ").toLowerCase().includes(query)),
    );
  }, [term, index, open]);
  const pageSize = 30;
  if (!index.faces.rows.length) return null;
  return (
    <details className="review-block face-browser" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>Browse faces ({index.faces.rows.length.toLocaleString()})</summary>
      <input
        type="search"
        aria-label="Filter faces"
        placeholder="Feature, part or surface"
        value={term}
        onChange={(e) => {
          setTerm(e.target.value);
          setOffset(0);
        }}
      />
      <div role="list" aria-label="Named faces">
        {rows.slice(offset, offset + pageSize).map((face, i) => (
          <div key={face.name + "-" + i} role="listitem" className="feature-row">
            <button
              aria-pressed={active === face.name}
              aria-label={"Select " + face.name}
              onClick={() => choose(face.name)}
            >
              <MousePointer2 />
              <span>
                {face.name}
                <small>
                  {[
                    face.type,
                    face.area_mm2 !== null && face.area_mm2 !== undefined
                      ? face.area_mm2.toLocaleString(undefined, { maximumFractionDigits: 3 }) + " mm²"
                      : "",
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </span>
            </button>
            <button title="Focus on face" aria-label={"Focus on " + face.name} onClick={() => focus(face.name)}>
              <Focus />
            </button>
          </div>
        ))}
        {!rows.length && <p>No matching named faces.</p>}
      </div>
      {rows.length > pageSize && (
        <div className="feature-row">
          <button disabled={offset === 0} onClick={() => setOffset(offset - pageSize)}>
            Previous
          </button>
          <span>
            {offset + 1}–{Math.min(rows.length, offset + pageSize)} of {rows.length}
          </span>
          <button disabled={offset + pageSize >= rows.length} onClick={() => setOffset(offset + pageSize)}>
            Next
          </button>
        </div>
      )}
    </details>
  );
}

export function validPoint(point?: Vec): point is Vec {
  return Array.isArray(point) && point.length === 3 && point.every(Number.isFinite);
}

import { useEffect, useRef, useState } from "react";
import { ArrowRight, Box, Clock3, Focus, Search, X } from "lucide-react";
import { searchCommands, type Command } from "./commandSearch";
import "./Commands.css";

export function Commands({
  actions,
  close,
  shortcuts,
}: {
  actions: Command[];
  close: () => void;
  shortcuts: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const [search, update] = useState("");
  const [row, setRow] = useState(0);
  const results = searchCommands(actions, search);
  const selected = Math.min(row, results.length - 1);
  useEffect(() => {
    const el = ref.current!;
    el.showModal();
    const field = el.querySelector("input");
    field?.focus({ preventScroll: true });
    return () => el.close();
  }, []);
  useEffect(() => {
    const hit = list.current?.children[selected];
    hit?.scrollIntoView({ block: "nearest" });
  }, [selected, search]);
  function choose(item?: Command) {
    if (!item) return;
    ref.current?.close();
    close();
    item.run();
  }
  return (
    <dialog
      aria-label="Command palette"
      className="command-box"
      ref={ref}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
    >
      <div className="command-search">
        <Search />
        <input
          autoFocus
          aria-label="Find a command"
          role="combobox"
          aria-expanded="true"
          aria-controls="command-results"
          aria-autocomplete="list"
          aria-activedescendant={selected >= 0 ? "action-" + selected : undefined}
          autoComplete="off"
          placeholder="Search actions, models or faces"
          value={search}
          onChange={(event) => {
            update(event.target.value);
            setRow(0);
          }}
          onKeyDown={(e) => {
            if (e.nativeEvent.isComposing || !results.length) return;
            if (e.key === "ArrowUp" || e.key === "ArrowDown") {
              e.preventDefault();
              setRow((selected + (e.key === "ArrowUp" ? -1 : 1) + results.length) % results.length);
            } else if (e.key === "Enter") {
              e.preventDefault();
              choose(results[selected]);
            }
          }}
        />
        <button aria-label="Close command palette" onClick={close}>
          <X />
        </button>
      </div>
      <div role="listbox" id="command-results" ref={list} aria-label="Matching commands">
        {results.map((item, i) => {
          const Icon =
            item.group === "Model"
              ? Box
              : item.group === "Revision"
                ? Clock3
                : item.group === "Face"
                  ? Focus
                  : ArrowRight;
          return (
            <button
              key={i}
              id={"action-" + i}
              role="option"
              aria-selected={selected === i}
              tabIndex={-1}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => choose(item)}
            >
              <Icon />
              <span>{item.label}</span>
              <small>{item.group}</small>
              {shortcuts && item.shortcut && <kbd>{item.shortcut}</kbd>}
            </button>
          );
        })}
      </div>
      {!results.length && <p role="status">No matches. Try “fit”, “plate” or a model name.</p>}
      <div className="command-tip">
        <span>↑ ↓ Navigate</span>
        <span>Enter Choose</span>
        <span>Esc Close</span>
      </div>
    </dialog>
  );
}

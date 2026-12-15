/** Search local, enabled viewer actions. Project labels are plain text. */
export type Command = {
  label: string;
  group: string;
  run: () => void;
  shortcut?: string;
  words?: string;
};
function fold(text: string) {
  return text
    .normalize("NFKC")
    .toLowerCase()
    .replace(/[_\-\/]+/g, " ");
}
export function searchCommands(commands: Command[], input: string) {
  const key = fold(input).trim();
  if (!key) return commands.slice(0, 50);
  const query = key.split(/\s+/);
  const matches: { score: number; action: Command }[] = [];
  for (const action of commands) {
    const title = fold(action.label);
    const hits = fold(action.group + " " + action.label + " " + (action.words ?? ""));
    if (!query.every((term) => hits.includes(term))) continue;
    const score =
      title === key
        ? 0
        : title.startsWith(key)
          ? 1
          : title.includes(key)
            ? 2
            : query.every((term) => title.includes(term))
              ? 3
              : 4;
    matches.push({ action, score });
  }
  return matches
    .sort((a, b) => a.score - b.score)
    .slice(0, 50)
    .map((entry) => entry.action);
}

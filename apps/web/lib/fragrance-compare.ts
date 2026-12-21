export type NoteSet = { id: string; notes: string[]; accords: string[] };

export type NoteComparison = {
  shared: string[];
  only: Record<string, string[]>;
  sharedAccords: string[];
  comparable: boolean;
};

/** Trimmed, case-insensitive unique terms; the first casing wins. */
function unique(terms: string[]): Map<string, string> {
  const out = new Map<string, string>();
  for (const term of terms) {
    const text = term.trim();
    if (text && !out.has(text.toLowerCase())) out.set(text.toLowerCase(), text);
  }
  return out;
}

function intersect(maps: Map<string, string>[]): string[] {
  const [first, ...rest] = maps;
  if (!first) return [];
  return [...first].filter(([key]) => rest.every((m) => m.has(key))).map(([, text]) => text);
}

/** Shared notes, notes only one fragrance has, and shared accords, from note sets alone. */
export function compareNotes(sets: NoteSet[]): NoteComparison {
  const withNotes = sets.filter((s) => unique(s.notes).size > 0);
  const withAccords = sets.map((s) => unique(s.accords));
  const sharedAccords =
    sets.length >= 2 && withAccords.every((m) => m.size > 0) ? intersect(withAccords) : [];
  if (withNotes.length < 2) {
    return { shared: [], only: {}, sharedAccords, comparable: false };
  }
  const maps = withNotes.map((s) => unique(s.notes));
  const shared = intersect(maps);
  const sharedKeys = new Set(shared.map((t) => t.toLowerCase()));
  const only: Record<string, string[]> = {};
  withNotes.forEach((s, i) => {
    const map = maps[i];
    if (!map) return;
    only[s.id] = [...map].filter(([key]) => !sharedKeys.has(key)).map(([, text]) => text);
  });
  return { shared, only, sharedAccords, comparable: true };
}

/** The fragrance part of a chat message and the details the panel fetches for it. */

export type FragranceItem = {
  id: string;
  house: string;
  name: string;
  concentration: string | null;
  reasons: string[];
  status: "found" | "assumed_concentration";
  conflicts: string[];
};

/** A data-fragrances part: the durable reference to one find or compare. */
export type FragrancesPartData = {
  kind: "results" | "compare";
  searchId: string;
  title: string;
  items: FragranceItem[];
  tasteUsed: string[];
  generic: boolean;
  relaxed: boolean;
  nothingMatched: boolean;
};

export const MOST_RESULTS = 6;
export const MOST_COMPARED = 3;

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

const text = (value: unknown): string | null =>
  typeof value === "string" && value.trim() !== "" ? value.trim() : null;

const texts = (value: unknown): string[] =>
  Array.isArray(value) ? value.flatMap((v) => text(v) ?? []) : [];

function parseItem(value: unknown): FragranceItem | null {
  if (!isRecord(value)) return null;
  const id = text(value.id);
  const house = text(value.house);
  const name = text(value.name);
  if (!id || !house || !name) return null;
  return {
    id,
    house,
    name,
    concentration: text(value.concentration),
    reasons: texts(value.reasons),
    status: value.status === "assumed_concentration" ? "assumed_concentration" : "found",
    conflicts: texts(value.conflicts),
  };
}

/** The part as the workspace reads it, or null when it is of a shape we do not read. */
export function parseFragrancesPart(data: unknown): FragrancesPartData | null {
  if (!isRecord(data) || data.v !== 1) return null;
  const { kind } = data;
  if (kind !== "results" && kind !== "compare") return null;
  const searchId = text(data.search_id);
  if (!searchId || !Array.isArray(data.items)) return null;
  const cap = kind === "results" ? MOST_RESULTS : MOST_COMPARED;
  const items = data.items.flatMap((entry) => parseItem(entry) ?? []).slice(0, cap);
  if (items.length === 0) return null;
  return {
    kind,
    searchId,
    title: text(data.title) ?? (kind === "results" ? "Fragrance picks" : "Comparing fragrances"),
    items,
    tasteUsed: texts(data.taste_used),
    generic: data.generic === true,
    relaxed: data.relaxed === true,
    nothingMatched: data.nothing_matched === true,
  };
}

/** What the detail endpoint knows about one fragrance. */
export type FragranceDetail = {
  id: string;
  notes: string[];
  accords: string[];
  projectionLabel: string | null;
  year: number | null;
  audience: string | null;
  url: string | null;
};

const MAX_NOTES = 5;

/** A link only when it is https on 10ml.com. */
function tenMlUrl(value: unknown): string | null {
  if (typeof value !== "string") return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && url.hostname === "10ml.com" ? url.href : null;
  } catch {
    return null;
  }
}

function parseDetail(value: unknown): FragranceDetail | null {
  if (!isRecord(value)) return null;
  const id = text(value.id);
  if (!id) return null;
  return {
    id,
    notes: texts(value.notes).slice(0, MAX_NOTES),
    accords: texts(value.accords),
    projectionLabel: text(value.projection_label),
    year: typeof value.year === "number" && Number.isInteger(value.year) ? value.year : null,
    audience: text(value.audience),
    url: tenMlUrl(value.url),
  };
}

/** Notes and links for some fragrances; null on any failure, so the cards fall back to name and house. */
export async function fetchFragranceDetails(
  ids: string[],
  signal: AbortSignal,
): Promise<FragranceDetail[] | null> {
  try {
    const query = new URLSearchParams({ ids: ids.join(",") });
    const response = await fetch(`/api/fragrances?${query.toString()}`, { signal });
    if (response.status !== 200) return null;
    const body: unknown = await response.json();
    if (!isRecord(body) || !Array.isArray(body.fragrances)) return null;
    return body.fragrances.flatMap((entry) => parseDetail(entry) ?? []);
  } catch {
    return null;
  }
}

/** The notes a card shows: the key notes, else the pyramid top to base, without repeats. */
export function mergedNotes(
  keyNotes: string[] | null,
  pyramid: { top: string[] | null; heart: string[] | null; base: string[] | null } | null,
): string[] {
  const notes = keyNotes?.length
    ? keyNotes
    : [...(pyramid?.top ?? []), ...(pyramid?.heart ?? []), ...(pyramid?.base ?? [])];
  return [...new Set(notes)];
}

/** Notes as one line. */
export const noteLine = (notes: string[]): string => [...new Set(notes)].join(" · ");

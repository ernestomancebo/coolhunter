/** The scents a shopper has stated in the chat: wire contract, signed-in browser client and edits. */
import { fragranceQuizApi } from "./fragrance-quiz";
import { type Fetch, ProblemError, bool, call, list, orNull, record, text } from "./profile";

/** A note as the shopper said it; `scent_class` is a quiz class id, and `guessed` marks a model's proposal. */
export type ScentNote = { note: string; scent_class: string | null; guessed: boolean };
export type ScentsView = { liked: ScentNote[]; avoided: ScentNote[]; confirmed_at: string };
export type ScentKind = "liked" | "avoided";

function parseNote(raw: unknown): ScentNote {
  const r = record(raw, "scent note");
  return {
    note: text(r.note, "scent note"),
    scent_class: orNull(r.scent_class, (v) => text(v, "scent class")),
    guessed: bool(r.guessed, "scent guessed"),
  };
}

export function parseScents(raw: unknown): ScentsView | null {
  return orNull(raw, (value) => {
    const r = record(value, "scents");
    return {
      liked: list(r.liked, "liked scents", parseNote),
      avoided: list(r.avoided, "avoided scents", parseNote),
      confirmed_at: text(r.confirmed_at, "scents confirmed_at"),
    };
  });
}

const SCENTS = "/api/profile/scents";

export const scentsApi = {
  /** Replaces both lists; empty lists clear the fact and read back as null. */
  replace: async (liked: ScentNote[], avoided: ScentNote[], f: Fetch = fetch) =>
    parseScents(await (await call(f, "PUT", SCENTS, { liked, avoided })).json()),
  clear: async (f: Fetch = fetch): Promise<void> => {
    await call(f, "DELETE", SCENTS);
  },
};

/** Clears the quiz result and the stated scents. */
export async function clearFragrance(f: Fetch = fetch): Promise<void> {
  await fragranceQuizApi.clear(f);
  await scentsApi.clear(f);
}

/** The lists without one note; the others stay exactly as stored. */
export function withoutNote(
  scents: Pick<ScentsView, "liked" | "avoided">,
  kind: ScentKind,
  note: string,
): { liked: ScentNote[]; avoided: ScentNote[] } {
  const keep = (notes: ScentNote[], which: ScentKind) =>
    which === kind ? notes.filter((n) => n.note !== note) : notes;
  return { liked: keep(scents.liked, "liked"), avoided: keep(scents.avoided, "avoided") };
}

export type RemoveDeps = {
  replace(liked: ScentNote[], avoided: ScentNote[]): Promise<ScentsView | null>;
  refresh(): Promise<void>;
};

/**
 * Removes one note. A refused write because a quiz now exists (409) refreshes the profile and is not
 * an error: the quiz replaced the scents. Any other failure is reported and nothing refreshes.
 */
export async function removeScent(
  scents: ScentsView,
  kind: ScentKind,
  note: string,
  deps: RemoveDeps,
): Promise<"removed" | "conflict" | "failed"> {
  const next = withoutNote(scents, kind, note);
  try {
    await deps.replace(next.liked, next.avoided);
  } catch (error) {
    if (error instanceof ProblemError && error.status === 409) {
      await deps.refresh();
      return "conflict";
    }
    return "failed";
  }
  await deps.refresh();
  return "removed";
}

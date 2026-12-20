/** Fragrance quiz wire contract and signed-in browser client. */
import { type Fetch, bool, call, fail, list, oneOf, orNull, record, text } from "./profile";

const QUESTION_IDS = [
  "favourites",
  "notes",
  "moods",
  "impressions",
  "occasions",
  "projection",
  "avoids",
] as const;
export type FragranceQuestionId = (typeof QUESTION_IDS)[number];
export type FragranceOption = { id: string; label: string; description: string };
export type FragranceQuestion = {
  id: FragranceQuestionId;
  title: string;
  hint: string;
  min_choices: number;
  max_choices: number;
  options: FragranceOption[];
  unsure: boolean;
};
export type FragranceDefinition = { version: number; questions: FragranceQuestion[] };
export type Favorite = { provider_id: string | null; label: string };
export type FragranceAnswers = {
  version: number;
  favourites: Favorite[];
  notes: string[];
  moods: string[];
  impressions: string[];
  occasions: string[];
  projection: string;
  avoids: string[];
};
export type FragranceProfile = {
  id: string;
  house: string;
  name: string;
  concentration: string | null;
  family: string | null;
  accords: string[] | null;
  key_notes: string[] | null;
  pyramid: { top: string[] | null; heart: string[] | null; base: string[] | null } | null;
  occasions: string[] | null;
  projection: number | null;
  longevity: number | null;
  character: string | null;
  source_url: string | null;
};
export type Family = "fresh" | "floral" | "amber" | "woody";
export type FragrancePreferences = {
  affinities: { family: Family; percent: number }[];
  title: string;
  answers: FragranceAnswers;
};
export type FragrancePreview = {
  preferences: FragrancePreferences;
  matches: { fragrance: FragranceProfile; score: number; reasons: string[] }[];
  availability: "ready" | "partial" | "unavailable";
};
export type FragranceView = {
  version: number;
  confirmed_at: string;
  preferences: FragrancePreferences;
};
const number = (value: unknown, what: string) =>
  typeof value === "number" && Number.isFinite(value) ? value : fail(what);
const strings = (v: unknown) => list(v, "strings", (s) => text(s, "string"));
const nullableText = (v: unknown) => orNull(v, (s) => text(s, "fragrance text"));
const nullableNumber = (v: unknown) => orNull(v, (s) => number(s, "fragrance number"));
const nullableStrings = (v: unknown) => orNull(v, strings);

export function parseFragranceDefinition(raw: unknown): FragranceDefinition {
  const r = record(raw, "fragrance definition");
  const questions = list(r.questions, "fragrance questions", (entry) => {
    const q = record(entry, "fragrance question");
    return {
      id: oneOf(q.id, QUESTION_IDS, "question id"),
      title: text(q.title, "question title"),
      hint: text(q.hint, "question hint"),
      min_choices: number(q.min_choices, "minimum"),
      max_choices: number(q.max_choices, "maximum"),
      unsure: bool(q.unsure, "unsure"),
      options: list(q.options, "options", (v) => {
        const o = record(v, "option");
        return {
          id: text(o.id, "option id"),
          label: text(o.label, "option label"),
          description: text(o.description, "option description"),
        };
      }),
    };
  });
  if (
    questions.length !== QUESTION_IDS.length ||
    questions.some(
      (q, i) =>
        q.id !== QUESTION_IDS[i] ||
        !Number.isInteger(q.min_choices) ||
        !Number.isInteger(q.max_choices) ||
        q.min_choices < 0 ||
        q.max_choices < q.min_choices,
    )
  )
    fail("fragrance question sequence or limits");
  return { version: number(r.version, "quiz version"), questions };
}
export function parseFragranceProfile(raw: unknown): FragranceProfile {
  const r = record(raw, "fragrance");
  return {
    id: text(r.id, "fragrance id"),
    house: text(r.house, "fragrance house"),
    name: text(r.name, "fragrance name"),
    concentration: nullableText(r.concentration),
    family: nullableText(r.family),
    accords: nullableStrings(r.accords),
    key_notes: nullableStrings(r.key_notes),
    pyramid: orNull(r.pyramid, (v) => {
      const p = record(v, "pyramid");
      return {
        top: nullableStrings(p.top),
        heart: nullableStrings(p.heart),
        base: nullableStrings(p.base),
      };
    }),
    occasions: nullableStrings(r.occasions),
    projection: nullableNumber(r.projection),
    longevity: nullableNumber(r.longevity),
    character: nullableText(r.character),
    source_url: nullableText(r.source_url),
  };
}
function parseAnswers(raw: unknown): FragranceAnswers {
  const r = record(raw, "fragrance answers");
  return {
    version: number(r.version, "version"),
    favourites: list(r.favourites, "favourites", (entry) => {
      const f = record(entry, "favorite");
      return { provider_id: nullableText(f.provider_id), label: text(f.label, "favorite label") };
    }),
    notes: strings(r.notes),
    moods: strings(r.moods),
    impressions: strings(r.impressions),
    occasions: strings(r.occasions),
    projection: text(r.projection, "projection"),
    avoids: strings(r.avoids),
  };
}
function parsePreferences(raw: unknown): FragrancePreferences {
  const r = record(raw, "fragrance preferences");
  return {
    title: text(r.title, "profile title"),
    answers: parseAnswers(r.answers),
    affinities: list(r.affinities, "affinities", (entry) => {
      const a = record(entry, "affinity");
      const percent = number(a.percent, "percent");
      if (percent < 0 || percent > 100) fail("percent");
      return {
        family: oneOf(a.family, ["fresh", "floral", "amber", "woody"] as const, "family"),
        percent,
      };
    }),
  };
}
export function parseFragrancePreview(raw: unknown): FragrancePreview {
  const r = record(raw, "fragrance preview");
  return {
    preferences: parsePreferences(r.preferences),
    matches: list(r.matches, "matches", (entry) => {
      const m = record(entry, "match");
      return {
        fragrance: parseFragranceProfile(m.fragrance),
        score: number(m.score, "score"),
        reasons: strings(m.reasons),
      };
    }),
    availability: oneOf(
      r.availability,
      ["ready", "partial", "unavailable"] as const,
      "availability",
    ),
  };
}
export function parseFragranceView(raw: unknown): FragranceView {
  const r = record(raw, "fragrance view");
  return {
    version: number(r.version, "version"),
    confirmed_at: text(r.confirmed_at, "confirmed at"),
    preferences: parsePreferences(r.preferences),
  };
}
const QUIZ = "/api/profile/fragrance-quiz";
export const fragranceQuizApi = {
  definition: async (f: Fetch = fetch) =>
    parseFragranceDefinition(await (await call(f, "GET", QUIZ)).json()),
  searchFavorites: async (query: string, f: Fetch = fetch) =>
    list(
      await (await call(f, "GET", `${QUIZ}/favorites?q=${encodeURIComponent(query)}`)).json(),
      "favorites",
      parseFragranceProfile,
    ),
  preview: async (answers: FragranceAnswers, f: Fetch = fetch) =>
    parseFragrancePreview(await (await call(f, "POST", `${QUIZ}/preview`, answers)).json()),
  confirm: async (answers: FragranceAnswers, f: Fetch = fetch) =>
    parseFragranceView(await (await call(f, "PUT", QUIZ, answers)).json()),
  clear: async (f: Fetch = fetch): Promise<void> => {
    await call(f, "DELETE", QUIZ);
  },
};
export const DATA_CREDIT_URL = "https://10ml.com/perfume-api";
export const DATA_CREDIT = "Data: 10ML Fragrance Index";

/** Mirrors the server's favourite-name normalisation: case, accents and spacing. */
export function normalizeFragranceName(value: string): string {
  return value
    .toLowerCase()
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .split(/\s+/)
    .filter(Boolean)
    .join(" ");
}

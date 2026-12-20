/** The personal style quiz as the API sends it, and a client for the web app's /api/profile/style-quiz routes. */

import {
  type Fetch,
  type PersonalStyleView,
  call,
  fail,
  list,
  oneOf,
  orNull,
  parsePersonalStyle,
  record,
  text,
} from "@/lib/profile";

export type Archetype =
  | "sporty"
  | "classic"
  | "elegant"
  | "romantic"
  | "creative"
  | "dramatic"
  | "magnetic";
export type QuizOption = { id: string; label: string; archetype: Archetype | null };
export type QuizQuestion = {
  id: string;
  prompt: string;
  required: boolean;
  min_choices: number;
  max_choices: number;
  options: QuizOption[];
};
export type QuizDefinition = { version: number; questions: QuizQuestion[] };
/** The shopper's picks: option ids by question id. */
export type QuizAnswers = Record<string, string[]>;
export type StyleResult = {
  affinities: { archetype: Archetype; percent: number }[];
  primary: Archetype[];
  secondary: Archetype[];
  liked: string[];
  avoided: string[];
};

const ARCHETYPES = [
  "sporty",
  "classic",
  "elegant",
  "romantic",
  "creative",
  "dramatic",
  "magnetic",
] as const;

const num = (value: unknown, what: string): number =>
  typeof value === "number" ? value : fail(what);

const archetype = (v: unknown) => oneOf(v, ARCHETYPES, "archetype");

function parseOption(raw: unknown): QuizOption {
  const r = record(raw, "quiz option");
  return {
    id: text(r.id, "option id"),
    label: text(r.label, "option label"),
    archetype: orNull(r.archetype, archetype),
  };
}

function parseQuestion(raw: unknown): QuizQuestion {
  const r = record(raw, "quiz question");
  return {
    id: text(r.id, "question id"),
    prompt: text(r.prompt, "question prompt"),
    required: typeof r.required === "boolean" ? r.required : fail("question required"),
    min_choices: num(r.min_choices, "question min_choices"),
    max_choices: num(r.max_choices, "question max_choices"),
    options: list(r.options, "question options", parseOption),
  };
}

export function parseQuizDefinition(raw: unknown): QuizDefinition {
  const r = record(raw, "quiz definition");
  return {
    version: num(r.version, "quiz version"),
    questions: list(r.questions, "quiz questions", parseQuestion),
  };
}

export function parseStyleResult(raw: unknown): StyleResult {
  const r = record(raw, "style result");
  const archetypes = (v: unknown, what: string) => list(v, what, archetype);
  return {
    affinities: list(r.affinities, "affinities", (a) => {
      const e = record(a, "affinity");
      return { archetype: archetype(e.archetype), percent: num(e.percent, "affinity percent") };
    }),
    primary: archetypes(r.primary, "primary"),
    secondary: archetypes(r.secondary, "secondary"),
    liked: list(r.liked, "liked", (v) => text(v, "liked")),
    avoided: list(r.avoided, "avoided", (v) => text(v, "avoided")),
  };
}

export function toWire(answers: QuizAnswers): {
  answers: { question_id: string; option_ids: string[] }[];
} {
  return {
    answers: Object.entries(answers).map(([question_id, option_ids]) => ({
      question_id,
      option_ids,
    })),
  };
}

const QUIZ = "/api/profile/style-quiz";

export const styleQuizApi = {
  definition: async (f: Fetch = fetch): Promise<QuizDefinition> =>
    parseQuizDefinition(await (await call(f, "GET", QUIZ)).json()),
  preview: async (answers: QuizAnswers, f: Fetch = fetch): Promise<StyleResult> =>
    parseStyleResult(await (await call(f, "POST", `${QUIZ}/preview`, toWire(answers))).json()),
  confirm: async (answers: QuizAnswers, f: Fetch = fetch): Promise<PersonalStyleView> =>
    parsePersonalStyle(await (await call(f, "PUT", QUIZ, toWire(answers))).json()),
  clear: async (f: Fetch = fetch): Promise<void> => {
    await call(f, "DELETE", QUIZ);
  },
};

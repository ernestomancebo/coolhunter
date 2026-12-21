import { type FragranceView, parseFragranceView } from "@/lib/fragrance-quiz";
import { parseStyleResult, type StyleResult } from "@/lib/style-quiz";

/** The profile as the API sends it (snake_case), and a client for the web app's /api/profile routes. */

export type Gender = "female" | "male" | "non-binary";
export type SizeNotation = "letter" | "number" | "waist_length";
export type OnboardingStep = "gender" | "sizes" | "colour" | "shopping";
export type OnboardingOutcome = "completed" | "skipped";
export type StudyStep = "awaiting_selfie" | "q_jewellery" | "q_tan" | "playback" | "confirmed";

export type SizeView = { garment_class: string; notation: SizeNotation; value: string };
export type ColourView = { season: string; palette: string[]; neutrals: string[] };
export type OnboardingView = {
  needed: boolean;
  onboarded: { outcome: OnboardingOutcome; at: string } | null;
  incomplete: OnboardingStep[];
  signal: boolean;
};
export type PersonalStyleView = StyleResult & { version: number; confirmed_at: string };
export type ShoppingDepartment = "mens" | "womens" | "any" | "unisex";
export type ClothingCategory = "colour" | "material" | "silhouette" | "aesthetic" | "brand";
export type ClothingPolarity = "like" | "avoid" | "exclude";
export type ClothingChoice = {
  category: ClothingCategory;
  value: string;
  polarity: ClothingPolarity;
};
/** A choice the shopper confirmed at `confirmed_at`. */
export type ClothingPreference = ClothingChoice & { confirmed_at: string };
export type ClothingPreferences = {
  department: ShoppingDepartment | null;
  department_confirmed_at: string | null;
  choices: ClothingPreference[];
};
/** A delta for PATCH /v1/profile; never the whole snapshot. */
export type ClothingPreferenceChange = {
  set_department?: ShoppingDepartment;
  clear_department?: boolean;
  upsert?: ClothingChoice[];
  remove?: { category: ClothingCategory; value: string }[];
  clear?: boolean;
};
export type ProfileView = {
  gender: Gender | null;
  sizes: SizeView[];
  colour: ColourView | null;
  country: string | null;
  currency: string | null;
  joined_at: string | null;
  onboarding: OnboardingView;
  personal_style: PersonalStyleView | null;
  fragrance: FragranceView | null;
  clothing_preferences: ClothingPreferences;
};
export type ProfileChange = {
  gender?: Gender;
  sizes?: SizeView[];
  clear_sizes?: string[];
  country?: string;
  currency?: string;
  onboarded?: OnboardingOutcome;
  clothing_preferences?: ClothingPreferenceChange;
};
export type StudyState = {
  step: StudyStep | null;
  season: string | null;
  palette: string[];
  neutrals: string[];
  white_reference: boolean | null;
  confirmed: boolean;
};

/** A problem+json response from the API; `slug` is its `type`. */
export class ProblemError extends Error {
  constructor(
    readonly slug: string,
    readonly status: number,
  ) {
    super(`${slug} (${status})`);
    this.name = "ProblemError";
  }
}

const GENDERS = ["female", "male", "non-binary"] as const;
const NOTATIONS = ["letter", "number", "waist_length"] as const;
const STEPS = ["gender", "sizes", "colour", "shopping"] as const;
const OUTCOMES = ["completed", "skipped"] as const;
const DEPARTMENTS = ["mens", "womens", "any", "unisex"] as const;
export const CLOTHING_CATEGORIES = [
  "colour",
  "material",
  "silhouette",
  "aesthetic",
  "brand",
] as const;
const POLARITIES = ["like", "avoid", "exclude"] as const;
const STUDY_STEPS = ["awaiting_selfie", "q_jewellery", "q_tan", "playback", "confirmed"] as const;

export function fail(what: string): never {
  throw new Error(`Unexpected ${what}`);
}

export function record(raw: unknown, what: string): Record<string, unknown> {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) fail(what);
  return raw as Record<string, unknown>;
}

export function text(value: unknown, what: string): string {
  return typeof value === "string" ? value : fail(what);
}

export function bool(value: unknown, what: string): boolean {
  return typeof value === "boolean" ? value : fail(what);
}

export function oneOf<T extends string>(value: unknown, allowed: readonly T[], what: string): T {
  return allowed.includes(value as T) ? (value as T) : fail(what);
}

export function list<T>(value: unknown, what: string, item: (entry: unknown) => T): T[] {
  return Array.isArray(value) ? value.map(item) : fail(what);
}

export const orNull = <T>(value: unknown, read: (v: unknown) => T): T | null =>
  value === null ? null : read(value);

function parseSize(raw: unknown): SizeView {
  const r = record(raw, "size");
  return {
    garment_class: text(r.garment_class, "size garment_class"),
    notation: oneOf(r.notation, NOTATIONS, "size notation"),
    value: text(r.value, "size value"),
  };
}

function parseColour(raw: unknown): ColourView {
  const r = record(raw, "colour");
  const colours = (v: unknown) => list(v, "colour list", (c) => text(c, "colour"));
  return {
    season: text(r.season, "season"),
    palette: colours(r.palette),
    neutrals: colours(r.neutrals),
  };
}

function parseOnboarding(raw: unknown): OnboardingView {
  const r = record(raw, "onboarding");
  return {
    needed: bool(r.needed, "onboarding needed"),
    onboarded: orNull(r.onboarded, (v) => {
      const o = record(v, "onboarded");
      return {
        outcome: oneOf(o.outcome, OUTCOMES, "onboarded outcome"),
        at: text(o.at, "onboarded at"),
      };
    }),
    incomplete: list(r.incomplete, "incomplete", (s) => oneOf(s, STEPS, "onboarding step")),
    signal: bool(r.signal, "onboarding signal"),
  };
}

export function parsePersonalStyle(raw: unknown): PersonalStyleView {
  const r = record(raw, "personal style");
  return {
    ...parseStyleResult(r),
    version: typeof r.version === "number" ? r.version : fail("personal style version"),
    confirmed_at: text(r.confirmed_at, "personal style confirmed_at"),
  };
}

export const EMPTY_CLOTHING_PREFERENCES: ClothingPreferences = {
  department: null,
  department_confirmed_at: null,
  choices: [],
};

/** An omitted field (an API from before this release) reads as nothing stated. */
export function parseClothingPreferences(raw: unknown): ClothingPreferences {
  if (raw === undefined || raw === null) return EMPTY_CLOTHING_PREFERENCES;
  const r = record(raw, "clothing preferences");
  return {
    department: orNull(r.department ?? null, (v) => oneOf(v, DEPARTMENTS, "department")),
    department_confirmed_at: orNull(r.department_confirmed_at ?? null, (v) =>
      text(v, "department_confirmed_at"),
    ),
    choices: list(r.choices ?? [], "clothing choices", (entry) => {
      const c = record(entry, "clothing choice");
      const value = text(c.value, "clothing value");
      if (value.trim() === "") fail("clothing value");
      return {
        category: oneOf(c.category, CLOTHING_CATEGORIES, "clothing category"),
        value,
        polarity: oneOf(c.polarity, POLARITIES, "clothing polarity"),
        confirmed_at: text(c.confirmed_at, "clothing confirmed_at"),
      };
    }),
  };
}

const sameKey = (a: { category: string; value: string }, b: { category: string; value: string }) =>
  a.category === b.category && a.value.trim().toLowerCase() === b.value.trim().toLowerCase();

/** What the screen shows while a change saves; the API's answer replaces it. */
export function applyClothingChange(
  old: ClothingPreferences,
  change: ClothingPreferenceChange,
  now: string = new Date().toISOString(),
): ClothingPreferences {
  let { department, department_confirmed_at } = old;
  if (change.clear_department) {
    department = null;
    department_confirmed_at = null;
  } else if (change.set_department) {
    department = change.set_department;
    department_confirmed_at = now;
  }
  let choices = change.clear ? [] : old.choices;
  choices = choices.filter((c) => !(change.remove ?? []).some((k) => sameKey(c, k)));
  for (const choice of change.upsert ?? []) {
    choices = [...choices.filter((c) => !sameKey(c, choice)), { ...choice, confirmed_at: now }];
  }
  return { department, department_confirmed_at, choices };
}

export function parseProfile(raw: unknown): ProfileView {
  const r = record(raw, "profile");
  return {
    gender: orNull(r.gender, (v) => oneOf(v, GENDERS, "gender")),
    sizes: list(r.sizes, "sizes", parseSize),
    colour: orNull(r.colour, parseColour),
    country: orNull(r.country, (v) => text(v, "country")),
    currency: orNull(r.currency, (v) => text(v, "currency")),
    joined_at: orNull(r.joined_at, (v) => text(v, "joined_at")),
    onboarding: parseOnboarding(r.onboarding),
    personal_style: orNull(r.personal_style ?? null, parsePersonalStyle),
    fragrance: orNull(r.fragrance ?? null, parseFragranceView),
    clothing_preferences: parseClothingPreferences(r.clothing_preferences),
  };
}

export function parseStudyState(raw: unknown): StudyState {
  const r = record(raw, "study state");
  const colours = (v: unknown) => list(v, "colour list", (c) => text(c, "colour"));
  return {
    step: orNull(r.step, (v) => oneOf(v, STUDY_STEPS, "study step")),
    season: orNull(r.season, (v) => text(v, "season")),
    palette: colours(r.palette),
    neutrals: colours(r.neutrals),
    white_reference: orNull(r.white_reference, (v) => bool(v, "white_reference")),
    confirmed: bool(r.confirmed, "confirmed"),
  };
}

export type Fetch = typeof fetch;

async function problemOf(response: Response): Promise<ProblemError> {
  let slug = "unknown";
  try {
    const body: unknown = await response.json();
    if (
      typeof body === "object" &&
      body !== null &&
      typeof (body as { type?: unknown }).type === "string"
    ) {
      slug = (body as { type: string }).type;
    }
  } catch {
    // not JSON: keep the status alone
  }
  return new ProblemError(slug, response.status);
}

export async function call(
  fetchImpl: Fetch,
  method: string,
  path: string,
  body?: unknown,
): Promise<Response> {
  const response = await fetchImpl(path, {
    method,
    credentials: "same-origin",
    headers: body === undefined ? undefined : { "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) throw await problemOf(response);
  return response;
}

const PROFILE = "/api/profile";
const STUDY = "/api/profile/colour-study";

const asProfile = async (r: Response) => parseProfile(await r.json());
const asStudy = async (r: Response) => parseStudyState(await r.json());

export const getProfile = async (f: Fetch = fetch) => asProfile(await call(f, "GET", PROFILE));
export const patchProfile = async (change: ProfileChange, f: Fetch = fetch) =>
  asProfile(await call(f, "PATCH", PROFILE, change));
export const deleteProfile = async (f: Fetch = fetch): Promise<void> => {
  await call(f, "DELETE", PROFILE);
};

export const getStudy = async (f: Fetch = fetch) => asStudy(await call(f, "GET", STUDY));
export const startStudy = async (f: Fetch = fetch) => asStudy(await call(f, "POST", STUDY));
export const sendSelfie = async (pathname: string, f: Fetch = fetch) =>
  asStudy(await call(f, "POST", `${STUDY}/selfie`, { pathname }));
export const sendAnswers = async (jewellery: string, tan: string, f: Fetch = fetch) =>
  asStudy(await call(f, "POST", `${STUDY}/answers`, { jewellery, tan }));
export const confirmStudy = async (f: Fetch = fetch) =>
  asStudy(await call(f, "POST", `${STUDY}/confirm`));
export const discardStudy = async (f: Fetch = fetch): Promise<void> => {
  await call(f, "DELETE", STUDY);
};

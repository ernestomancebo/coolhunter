import { bool, call, type Fetch, fail, list, oneOf, orNull, record, text } from "@/lib/profile";

/** The closet as the API sends it (snake_case), and a client for the web app's /api/closet routes. */

const READINGS = ["reserved", "queued", "ready", "needs_retake", "failed"] as const;
const RETAKE_REASONS = ["person", "too_alike", "unreadable"] as const;
const FAMILIES = [
  "top",
  "shirt",
  "knit",
  "jacket",
  "coat",
  "bottoms",
  "one_piece",
  "shoes",
  "accessory",
] as const;
export const PATTERNS = [
  "plain",
  "striped",
  "checked",
  "dotted",
  "floral",
  "graphic",
  "other",
] as const;
const MATERIALS = [
  "leather",
  "denim",
  "cotton",
  "linen",
  "wool",
  "cashmere",
  "silk-satin",
  "velvet",
  "lace",
  "technical",
] as const;
const FITS = ["good", "poor"] as const;
const VERDICTS = ["stay", "combine", "upgrade", "go"] as const;

export type Reading = (typeof READINGS)[number];
export type RetakeReason = (typeof RETAKE_REASONS)[number];
export type Family = (typeof FAMILIES)[number];
export type Pattern = (typeof PATTERNS)[number];
export type Material = (typeof MATERIALS)[number];
export type Fit = (typeof FITS)[number];
export type Verdict = (typeof VERDICTS)[number];

export type Answer<T> = { value: T; asked_on: string };
export type GarmentColour = { name: string; lab: [number, number, number]; share: number };
export type Tip = { text: string; garment_id: string | null };
export type Judgement = { verdict: Verdict; reason: string; tip: Tip | null };
export type GarmentView = {
  id: string;
  reading: Reading;
  retake_reason: RetakeReason | null;
  stuck: boolean;
  kind: { family: Family | null; type: string | null };
  look: {
    colors: GarmentColour[];
    pattern: Pattern | null;
    details: string[];
    material: Material | null;
  };
  owner: {
    still_wears: Answer<boolean> | null;
    fit: Answer<Fit> | null;
    keep_anyway: boolean;
    checked: boolean;
  };
  has_picture: boolean;
  judgement: Judgement | null;
  created_at: string;
};
export type Gap = { role: string; label: string; text: string };
export type ClosetView = {
  garments: GarmentView[];
  gaps: Gap[];
  /** Every role, and whether it is looked for. */
  roles: Record<string, boolean>;
  keep_pictures: boolean | null;
};
/** A garment waiting for its photo, and the one path the photo may go to. */
export type Reservation = { id: string; upload_path: string };
export type Answers = {
  still_wears?: Record<string, boolean>;
  fit?: Record<string, Fit>;
  checked?: string[];
};
export type GarmentChange = {
  type?: string;
  color?: string;
  pattern?: Pattern;
  keep_anyway?: boolean;
};

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/** A lower-case UUID, the only form a garment id takes. */
export function isGarmentId(value: string): boolean {
  return UUID.test(value);
}

/** The version of the pictures question shown to the person. */
const PICTURES_WORDING = 1;

export type ClosetStatus = { enabled: boolean; to_check: number };

/** Whether the person has the closet, and how much waits to be checked; null when unreadable. */
export function parseClosetStatus(value: unknown): ClosetStatus | null {
  try {
    const r = record(value, "closet status");
    return { enabled: bool(r.enabled, "enabled"), to_check: num(r.to_check, "to_check") };
  } catch {
    return null;
  }
}

const num = (value: unknown, what: string): number =>
  typeof value === "number" ? value : fail(what);

function answer<T>(raw: unknown, what: string, read: (v: unknown) => T): Answer<T> | null {
  return orNull(raw, (v) => {
    const r = record(v, what);
    return { value: read(r.value), asked_on: text(r.asked_on, `${what} asked_on`) };
  });
}

function parseGarmentColour(raw: unknown): GarmentColour {
  const r = record(raw, "garment colour");
  const lab = list(r.lab, "lab", (v) => num(v, "lab value"));
  const [l, a, b] = lab;
  if (lab.length !== 3 || l === undefined || a === undefined || b === undefined) fail("lab");
  return { name: text(r.name, "colour name"), lab: [l, a, b], share: num(r.share, "share") };
}

function parseJudgement(raw: unknown): Judgement {
  const r = record(raw, "judgement");
  return {
    verdict: oneOf(r.verdict, VERDICTS, "verdict"),
    reason: text(r.reason, "reason"),
    tip: orNull(r.tip, (v) => {
      const t = record(v, "tip");
      return {
        text: text(t.text, "tip text"),
        garment_id: orNull(t.garment_id, (id) => text(id, "tip garment_id")),
      };
    }),
  };
}

function parseGarment(raw: unknown): GarmentView {
  const r = record(raw, "garment");
  const kind = record(r.kind, "kind");
  const look = record(r.look, "look");
  const owner = record(r.owner, "owner");
  return {
    id: text(r.id, "garment id"),
    reading: oneOf(r.reading, READINGS, "reading"),
    retake_reason: orNull(r.retake_reason, (v) => oneOf(v, RETAKE_REASONS, "retake reason")),
    stuck: bool(r.stuck, "stuck"),
    kind: {
      family: orNull(kind.family, (v) => oneOf(v, FAMILIES, "family")),
      type: orNull(kind.type, (v) => text(v, "type")),
    },
    look: {
      colors: list(look.colors, "colours", parseGarmentColour),
      pattern: orNull(look.pattern, (v) => oneOf(v, PATTERNS, "pattern")),
      details: list(look.details, "details", (v) => text(v, "detail")),
      material: orNull(look.material, (v) => oneOf(v, MATERIALS, "material")),
    },
    owner: {
      still_wears: answer(owner.still_wears, "still_wears", (v) => bool(v, "still_wears")),
      fit: answer(owner.fit, "fit", (v) => oneOf(v, FITS, "fit")),
      keep_anyway: bool(owner.keep_anyway, "keep_anyway"),
      checked: bool(owner.checked, "checked"),
    },
    has_picture: bool(r.has_picture, "has_picture"),
    judgement: orNull(r.judgement, parseJudgement),
    created_at: text(r.created_at, "created_at"),
  };
}

function parseGap(raw: unknown): Gap {
  const r = record(raw, "gap");
  return {
    role: text(r.role, "gap role"),
    label: text(r.label, "gap label"),
    text: text(r.text, "gap text"),
  };
}

/** The API's view of the closet, or null when it is not one. */
export function parseCloset(value: unknown): ClosetView | null {
  try {
    const r = record(value, "closet");
    return {
      garments: list(r.garments, "garments", parseGarment),
      gaps: list(r.gaps, "gaps", parseGap),
      roles: Object.fromEntries(
        Object.entries(record(r.roles, "roles")).map(([id, shown]) => [id, bool(shown, "role")]),
      ),
      keep_pictures: orNull(r.keep_pictures, (v) => bool(v, "keep_pictures")),
    };
  } catch {
    return null;
  }
}

function parseReservation(raw: unknown): Reservation {
  const r = record(raw, "reservation");
  return { id: text(r.id, "garment id"), upload_path: text(r.upload_path, "upload path") };
}

const CLOSET = "/api/closet";
const garment = (id: string) => `${CLOSET}/garments/${encodeURIComponent(id)}`;

const asCloset = async (r: Response) => parseCloset(await r.json()) ?? fail("closet");

export const closetApi = {
  view: async (f: Fetch = fetch) => asCloset(await call(f, "GET", CLOSET)),
  reserve: async (count: number, f: Fetch = fetch): Promise<Reservation[]> => {
    const response = await call(f, "POST", `${CLOSET}/garments`, { count });
    const body = record(await response.json(), "reservations");
    return list(body.garments, "reservations", parseReservation);
  },
  queue: async (ids: string[], f: Fetch = fetch): Promise<string[]> => {
    const response = await call(f, "POST", `${CLOSET}/garments/queue`, { ids });
    const body = record(await response.json(), "queued");
    return list(body.queued, "queued", (id) => text(id, "queued id"));
  },
  retake: async (id: string, isPrint: boolean, f: Fetch = fetch) => {
    const response = await call(f, "POST", `${garment(id)}/retake`, { is_print: isPrint });
    return parseReservation(await response.json());
  },
  answer: async (answers: Answers, f: Fetch = fetch) =>
    asCloset(await call(f, "POST", `${CLOSET}/answers`, answers)),
  change: async (id: string, change: GarmentChange, f: Fetch = fetch) =>
    asCloset(await call(f, "PATCH", garment(id), change)),
  remove: async (id: string, f: Fetch = fetch): Promise<void> => {
    await call(f, "DELETE", garment(id));
  },
  keepPictures: async (keep: boolean, f: Fetch = fetch) =>
    asCloset(await call(f, "PUT", `${CLOSET}/pictures`, { keep, wording: PICTURES_WORDING })),
  showRole: async (role: string, shown: boolean, f: Fetch = fetch) =>
    asCloset(await call(f, "PUT", `${CLOSET}/roles/${encodeURIComponent(role)}`, { shown })),
};

/**
 * The colour study's screens as a pure state machine, and the browser-side file check.
 * The state holds only what a screen shows (and the result's colours), never the readout.
 */
import { isSelfieContentType, MAX_SELFIE_BYTES } from "./selfie";

export type Jewellery = "gold" | "silver" | "both" | "unsure";
export type Tan = "tans" | "burns" | "both" | "unsure";

export type StudyUi =
  | { kind: "idle" }
  | { kind: "uploading" }
  | { kind: "measuring" }
  | { kind: "error"; slug: string }
  | { kind: "no_reference" }
  | { kind: "questions" }
  | { kind: "result"; season: string; palette: string[]; neutrals: string[] }
  | { kind: "confirmed" }
  | { kind: "timed_out" };

export type StudyEvent =
  | { type: "picked" }
  | { type: "uploaded" }
  | { type: "read"; whiteReference: boolean | null }
  | { type: "use_this_read" }
  | { type: "answered"; season: string; palette: string[]; neutrals: string[] }
  | { type: "change_answers" }
  | { type: "confirmed" }
  | { type: "failed"; slug: string }
  | { type: "timed_out" }
  | { type: "retake" };

export function studyReducer(state: StudyUi, event: StudyEvent): StudyUi {
  // A saved season is final: only a retake leaves it, never a late failure or timeout.
  if (state.kind === "confirmed" && event.type !== "retake") return state;
  switch (event.type) {
    case "picked":
      return { kind: "uploading" };
    case "uploaded":
      return state.kind === "uploading" ? { kind: "measuring" } : state;
    case "read":
      if (state.kind !== "uploading" && state.kind !== "measuring") return state;
      return event.whiteReference === false ? { kind: "no_reference" } : { kind: "questions" };
    case "use_this_read":
      return state.kind === "no_reference" ? { kind: "questions" } : state;
    case "answered":
      if (state.kind !== "questions") return state;
      return {
        kind: "result",
        season: event.season,
        palette: event.palette,
        neutrals: event.neutrals,
      };
    case "change_answers":
      return state.kind === "result" ? { kind: "questions" } : state;
    case "confirmed":
      return state.kind === "result" ? { kind: "confirmed" } : state;
    case "failed":
      return { kind: "error", slug: event.slug };
    case "timed_out":
      return { kind: "timed_out" };
    case "retake":
      return { kind: "idle" };
  }
}

export type ErrorSlug = "too-dark" | "no-face-found" | "invalid-photo" | "photo-too-large";

export const ERROR_COPY: Record<ErrorSlug, { title: string; hint: string }> = {
  "too-dark": {
    title: "That photo is too dark",
    hint: "I can't read your colours in low light. Stand by a window in daylight and face it.",
  },
  "no-face-found": {
    title: "I couldn't find your face",
    hint: "Face the camera, keep your whole face and hair in frame, and take off sunglasses or a hat.",
  },
  "invalid-photo": {
    title: "I can't use that file",
    hint: "Send a JPEG, PNG, WebP or HEIC photo.",
  },
  "photo-too-large": {
    title: "That photo is over 10 MB",
    hint: "Choose a smaller photo, or take a new one with the camera.",
  },
};

/** Shown for a failure the API did not name (a network error, a server error). */
export const GENERIC_ERROR = {
  title: "Something went wrong",
  hint: "Nothing was saved. Check your connection and try again.",
};

export const isErrorSlug = (slug: string): slug is ErrorSlug => slug in ERROR_COPY;

/** Stops a wrong type or an oversize file in the browser, before any upload. */
export function checkFile(file: { type: string; size: number }): "ok" | "bad-type" | "too-large" {
  if (!isSelfieContentType(file.type)) return "bad-type";
  if (file.size > MAX_SELFIE_BYTES) return "too-large";
  return "ok";
}

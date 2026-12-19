/** The colour study's steps as the API names them (StudyStep), in order. */
export const STUDY_STEPS = [
  "awaiting_selfie",
  "q_jewellery",
  "q_tan",
  "playback",
  "confirmed",
] as const;
export type StudyStep = (typeof STUDY_STEPS)[number];

export const STEP_LABELS: Record<StudyStep, string> = {
  awaiting_selfie: "Selfie",
  q_jewellery: "Jewellery",
  q_tan: "Tan",
  playback: "Your season",
  confirmed: "Confirmed",
};

export const SELFIE_HINT =
  "Send a selfie in daylight, holding a sheet of white paper next to your face.";

export function isStudyStep(value: unknown): value is StudyStep {
  return typeof value === "string" && (STUDY_STEPS as readonly string[]).includes(value);
}

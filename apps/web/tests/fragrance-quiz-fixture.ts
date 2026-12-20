import type {
  FragranceDefinition,
  FragranceAnswers,
  FragrancePreview,
  FragranceProfile,
} from "@/lib/fragrance-quiz";

export const answers: FragranceAnswers = {
  version: 1,
  favourites: [],
  notes: ["fruit"],
  moods: ["calm"],
  impressions: ["bold"],
  occasions: ["everyday"],
  projection: "close",
  avoids: [],
};
export const perfume: FragranceProfile = {
  id: "example-edt",
  house: "Example",
  name: "Scent",
  concentration: "Eau de toilette",
  family: "woody",
  accords: null,
  key_notes: ["cedar"],
  pyramid: null,
  occasions: null,
  projection: null,
  longevity: null,
  character: null,
  source_url: "https://10ml.com/sample",
};
export const result: FragrancePreview = {
  preferences: { title: "Woody", affinities: [{ family: "woody", percent: 100 }], answers },
  matches: [{ fragrance: perfume, score: 0.8, reasons: ["Matches your scent preference"] }],
  availability: "ready",
};
export const definition: FragranceDefinition = {
  version: 1,
  questions: [
    { id: "favourites", min_choices: 0, max_choices: 3, unsure: false, options: [] },
    {
      id: "notes",
      min_choices: 1,
      max_choices: 3,
      unsure: true,
      options: ["fruit", "woods", "floral", "citrus"],
    },
    { id: "moods", min_choices: 1, max_choices: 3, unsure: true, options: ["calm"] },
    { id: "impressions", min_choices: 1, max_choices: 3, unsure: true, options: ["bold"] },
    { id: "occasions", min_choices: 1, max_choices: 3, unsure: true, options: ["everyday"] },
    {
      id: "projection",
      min_choices: 1,
      max_choices: 1,
      unsure: true,
      options: ["close", "prominent"],
    },
    {
      id: "avoids",
      min_choices: 0,
      max_choices: 3,
      unsure: false,
      options: ["fruit", "woods", "no-fragrance"],
    },
  ].map((q) => ({
    ...q,
    title: q.id,
    hint: "Make a selection",
    options: q.options.map((id) => ({ id, label: id, description: "" })),
  })) as FragranceDefinition["questions"],
};

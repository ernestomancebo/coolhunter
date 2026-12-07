"use client";

import type { DataMessagePartProps } from "@assistant-ui/react";
import { swatch } from "@/lib/colours";
import { isStudyStep, SELFIE_HINT, STEP_LABELS, STUDY_STEPS } from "@/lib/study";

type StudyData = { step: unknown };
type PaletteData = { season?: unknown; colours?: unknown; confirmed?: unknown };
type ProfileData = { summary?: unknown };

/** data-study: where the colour study stands; nothing while none is going on. */
export function StudyPart({ data }: DataMessagePartProps<StudyData>) {
  const step = data?.step;
  if (!isStudyStep(step)) return null;
  const current = STUDY_STEPS.indexOf(step);
  return (
    <section aria-label="Colour study" className="my-2 rounded-lg border border-neutral-200 p-3 text-sm dark:border-neutral-700">
      <ol className="flex flex-wrap gap-2">
        {STUDY_STEPS.map((name, index) => (
          <li
            key={name}
            aria-current={index === current ? "step" : undefined}
            className={
              index === current
                ? "rounded-full bg-neutral-900 px-2 py-0.5 text-white dark:bg-neutral-100 dark:text-neutral-900"
                : index < current
                  ? "rounded-full px-2 py-0.5 text-neutral-500 line-through"
                  : "rounded-full px-2 py-0.5 text-neutral-500"
            }
          >
            {STEP_LABELS[name]}
          </li>
        ))}
      </ol>
      {step === "awaiting_selfie" && <p className="mt-2 text-neutral-700 dark:text-neutral-300">{SELFIE_HINT}</p>}
    </section>
  );
}

/** data-palette: the season and its colours, pending until the user confirms. */
export function PalettePart({ data }: DataMessagePartProps<PaletteData>) {
  const season = typeof data?.season === "string" ? data.season : null;
  const colours = Array.isArray(data?.colours)
    ? (data.colours as unknown[]).filter((c): c is string => typeof c === "string")
    : [];
  if (!season) return null;
  const confirmed = data?.confirmed === true;
  return (
    <section aria-label={`Palette for ${season}`} className="my-2 rounded-lg border border-neutral-200 p-3 dark:border-neutral-700">
      <header className="mb-2 flex items-baseline gap-2">
        <h3 className="font-semibold">{season}</h3>
        <span className="text-xs text-neutral-500">{confirmed ? "confirmed" : "not confirmed yet"}</span>
      </header>
      <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        {colours.map((name) => (
          <li key={name} className="flex items-center gap-2 text-sm">
            <span
              aria-hidden="true"
              className="inline-block h-5 w-5 shrink-0 rounded border border-neutral-300"
              style={{ backgroundColor: swatch(name) }}
            />
            {name}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** data-profile: what the shopper keeps about the user, after it changed. */
export function ProfilePart({ data }: DataMessagePartProps<ProfileData>) {
  const summary = typeof data?.summary === "string" ? data.summary.trim() : "";
  return (
    <section aria-label="Your profile" className="my-2 rounded-lg border border-neutral-200 p-3 text-sm dark:border-neutral-700">
      <h3 className="mb-1 font-semibold">Your profile</h3>
      <p className="whitespace-pre-line text-neutral-700 dark:text-neutral-300">
        {summary || "Your profile is empty."}
      </p>
    </section>
  );
}

export const DATA_PARTS = {
  by_name: { study: StudyPart, palette: PalettePart, profile: ProfilePart },
};

"use client";

import { type DataMessagePartProps, useAuiState } from "@assistant-ui/react";
import { useMemo } from "react";
import { swatch } from "@/lib/colours";
import { type FragrancesPartData, parseFragrancesPart } from "@/lib/fragrances";
import { type ProductsPartData, parseProductsPart } from "@/lib/products";
import {
  fragrancesReference,
  parseProfilePart,
  toReference,
} from "@/lib/search-results-controller";
import { isStudyStep, SELFIE_HINT, STEP_LABELS, STUDY_STEPS } from "@/lib/study";
import { RESULTS_PANEL_ID, useSearchResults } from "./search-results-context";

type StudyData = { step: unknown };
type PaletteData = { season?: unknown; colours?: unknown; confirmed?: unknown };
type ProfileData = { summary?: unknown };

/** data-study: where the colour study stands; nothing while none is going on. */
export function StudyPart({ data }: DataMessagePartProps<StudyData>) {
  const step = data?.step;
  if (!isStudyStep(step)) return null;
  const current = STUDY_STEPS.indexOf(step);
  return (
    <section
      aria-label="Colour study"
      className="my-2 rounded-lg border border-neutral-200 p-3 text-sm dark:border-neutral-700"
    >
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
      {step === "awaiting_selfie" && (
        <p className="mt-2 text-neutral-700 dark:text-neutral-300">{SELFIE_HINT}</p>
      )}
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
    <section
      aria-label={`Palette for ${season}`}
      className="my-2 rounded-lg border border-neutral-200 p-3 dark:border-neutral-700"
    >
      <header className="mb-2 flex items-baseline gap-2">
        <h3 className="font-semibold">{season}</h3>
        <span className="text-xs text-neutral-500">
          {confirmed ? "confirmed" : "not confirmed yet"}
        </span>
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
  const { summary } = parseProfilePart(data);
  return (
    <section
      aria-label="Your profile"
      className="my-2 rounded-lg border border-neutral-200 p-3 text-sm dark:border-neutral-700"
    >
      <h3 className="mb-1 font-semibold">Your profile</h3>
      <p className="whitespace-pre-line text-neutral-700 dark:text-neutral-300">
        {summary || "Your profile is empty."}
      </p>
    </section>
  );
}

/**
 * The chat's pointer at a search's results: one compact button with the search title and how
 * many products it returned. The products themselves only appear in the results panel.
 */
export function SearchReferenceButton({
  part,
  onOpen,
  current = false,
}: {
  part: ProductsPartData;
  onOpen(opener: HTMLButtonElement): void;
  /** Whether the panel shows this search right now. */
  current?: boolean;
}) {
  const count = part.items.length;
  const empty = count === 0;
  return (
    <button
      type="button"
      onClick={(event) => onOpen(event.currentTarget)}
      aria-controls={current ? RESULTS_PANEL_ID : undefined}
      aria-current={current ? "true" : undefined}
      className="my-2 flex max-w-full items-center gap-3 rounded-xl border border-neutral-300 px-3 py-2 text-left text-sm hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 aria-[current=true]:border-neutral-900 dark:border-neutral-700 dark:hover:bg-neutral-900 dark:focus-visible:outline-neutral-100 dark:aria-[current=true]:border-neutral-100"
    >
      <span className="font-semibold">{empty ? "No matches" : "View results"}</span>
      <span className="min-w-0 truncate">{part.title}</span>
      {!empty && (
        <span className="shrink-0 text-neutral-500">
          {count === 1 ? "1 product" : `${count} products`}
        </span>
      )}
    </button>
  );
}

/**
 * data-products: a search's reference button. It opens the search's immutable result set in
 * the results panel; a search that just finished streaming opens by itself on desktop (the
 * workspace provider announces it from the thread runtime, not from this mount).
 */
export function ProductsPart({ data }: DataMessagePartProps<unknown>) {
  const { openFrom, snapshot } = useSearchResults();
  const messageId = useAuiState((s) => s.message.id);
  const conversationId = useAuiState((s) => s.threadListItem.remoteId ?? null);
  const part = useMemo(() => parseProductsPart(data), [data]);
  if (!part) return null;
  const ref = toReference(part, conversationId, messageId);
  const shown = snapshot.selected;
  const current =
    snapshot.open &&
    shown !== null &&
    shown.searchId === ref.searchId &&
    shown.conversationId === ref.conversationId;
  return (
    <SearchReferenceButton
      part={part}
      current={current}
      onOpen={(opener) => openFrom(ref, opener)}
    />
  );
}

/** The chat's pointer at a fragrance find or compare, styled as the product reference button. */
export function FragrancesReferenceButton({
  part,
  onOpen,
  current = false,
}: {
  part: FragrancesPartData;
  onOpen(opener: HTMLButtonElement): void;
  current?: boolean;
}) {
  const count = part.items.length;
  const noun = count === 1 ? "1 fragrance" : `${count} fragrances`;
  const compare = part.kind === "compare";
  return (
    <button
      type="button"
      onClick={(event) => onOpen(event.currentTarget)}
      aria-controls={current ? RESULTS_PANEL_ID : undefined}
      aria-current={current ? "true" : undefined}
      className="my-2 flex max-w-full items-center gap-3 rounded-xl border border-neutral-300 px-3 py-2 text-left text-sm hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 aria-[current=true]:border-neutral-900 dark:border-neutral-700 dark:hover:bg-neutral-900 dark:focus-visible:outline-neutral-100 dark:aria-[current=true]:border-neutral-100"
    >
      {compare ? (
        <span className="font-semibold">Compare {noun}</span>
      ) : (
        <>
          <span className="font-semibold">View results</span>
          <span className="min-w-0 truncate">{part.title}</span>
          <span className="shrink-0 text-neutral-500">{noun}</span>
        </>
      )}
    </button>
  );
}

/** data-fragrances: a find's or compare's reference button; the workspace announces new ones. */
export function FragrancesPart({ data }: DataMessagePartProps<unknown>) {
  const { openFrom, snapshot } = useSearchResults();
  const conversationId = useAuiState((s) => s.threadListItem.remoteId ?? null);
  const part = useMemo(() => parseFragrancesPart(data), [data]);
  if (!part) return null;
  const ref = fragrancesReference(part, conversationId);
  const shown = snapshot.selected;
  const current =
    snapshot.open &&
    shown !== null &&
    shown.searchId === ref.searchId &&
    shown.conversationId === ref.conversationId;
  return (
    <FragrancesReferenceButton
      part={part}
      current={current}
      onOpen={(opener) => openFrom(ref, opener)}
    />
  );
}

export const DATA_PARTS = {
  by_name: {
    study: StudyPart,
    palette: PalettePart,
    profile: ProfilePart,
    products: ProductsPart,
    fragrances: FragrancesPart,
  },
};

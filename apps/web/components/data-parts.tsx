"use client";

import type { DataMessagePartProps } from "@assistant-ui/react";
import { useEffect, useState } from "react";
import { swatch } from "@/lib/colours";
import {
  chatCards,
  type ProductsState,
  parseProductsPart,
  productsUrl,
  stateFor,
} from "@/lib/products";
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
  const summary = typeof data?.summary === "string" ? data.summary.trim() : "";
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

/** The cards, or the reason there are none. */
export function ProductCards({ state }: { state: ProductsState }) {
  if (state.status === "loading") return null;
  if (state.status === "error") {
    if (state.reason === "busy") {
      return (
        <p className="my-2 text-sm text-neutral-500">
          Search providers are busy, try again in a moment.
        </p>
      );
    }
    if (state.reason === "unavailable") {
      return (
        <p className="my-2 text-sm text-neutral-500">These items aren&apos;t available any more.</p>
      );
    }
    return (
      <p className="my-2 text-sm text-neutral-500">
        Couldn&apos;t load these items. Try again shortly.
      </p>
    );
  }
  return (
    <ul aria-label="Products" className="my-2 grid grid-cols-1 gap-3 sm:grid-cols-2">
      {state.cards.map((card, index) =>
        card.kind === "gone" ? (
          <li
            key={index}
            className="rounded-lg border border-neutral-200 p-3 text-sm text-neutral-500 dark:border-neutral-700"
          >
            No longer available
          </li>
        ) : (
          <li
            key={index}
            className="flex flex-col gap-1 rounded-lg border border-neutral-200 p-3 text-sm dark:border-neutral-700"
          >
            {card.imageUrl && (
              // eslint-disable-next-line @next/next/no-img-element -- Shopify CDN hosts are not configured for next/image
              <img
                src={card.imageUrl}
                alt={card.title}
                loading="lazy"
                className="mb-1 aspect-square w-full rounded object-cover"
              />
            )}
            <h3 className="font-semibold">{card.title}</h3>
            {card.price && <p>{card.price}</p>}
            {card.seller && <p className="text-neutral-500">{card.seller}</p>}
            {card.size && <p className="text-neutral-500">Size {card.size}</p>}
            <a href={card.url} target="_blank" rel="noopener noreferrer" className="mt-1 underline">
              Open in shop
            </a>
          </li>
        ),
      )}
    </ul>
  );
}

/**
 * data-products: the items a catalog search found, as cards loaded once per mount.
 * Only the first CHAT_CARDS refs render here; the part data keeps them all.
 */
export function ProductsPart({ data }: DataMessagePartProps<unknown>) {
  const parsed = parseProductsPart(data);
  const part = parsed ? chatCards(parsed) : null;
  const url = part ? productsUrl(part) : null;
  const [loaded, setLoaded] = useState<{ url: string; state: ProductsState } | null>(null);
  // Another url means another set of items: show loading until its answer arrives.
  const state: ProductsState = loaded && loaded.url === url ? loaded.state : { status: "loading" };

  useEffect(() => {
    if (!part || !url) return;
    const controller = new AbortController();
    (async () => {
      try {
        const response = await fetch(url, { signal: controller.signal });
        const body = response.status === 200 ? await response.json() : null;
        setLoaded({ url, state: stateFor(response.status, body, part.items) });
      } catch {
        if (!controller.signal.aborted)
          setLoaded({ url, state: { status: "error", reason: "failed" } });
      }
    })();
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the url is the part's identity
  }, [url]);

  if (!part) return null;
  return <ProductCards state={state} />;
}

export const DATA_PARTS = {
  by_name: { study: StudyPart, palette: PalettePart, profile: ProfilePart, products: ProductsPart },
};

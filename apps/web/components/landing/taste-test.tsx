"use client";

import Link from "next/link";
import { useState } from "react";
import { buttonClass } from "@/components/ui/button";
import {
  NO_PICKS,
  pickedCount,
  TASTE_PALETTES,
  TASTE_SCENTS,
  TASTE_SIZES,
  TASTE_TOTAL,
  type TastePicks,
  tasteHeading,
  tasteHint,
  tasteRows,
} from "@/lib/taste-test";

const option =
  "min-h-11 rounded-tile border-2 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg";
const on = "border-fg bg-fg text-bg";
const off = "border-line bg-bg text-fg hover:bg-raised";

function Group({
  title,
  label,
  children,
}: {
  title: string;
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <p className="mb-3 text-sm font-semibold">{title}</p>
      <div role="group" aria-label={label} className="flex flex-wrap gap-2">
        {children}
      </div>
    </div>
  );
}

/** A three-tap preview of the profile game. The picks live in this component only: nothing is stored or sent. */
export function TasteTest() {
  const [picks, setPicks] = useState<TastePicks>(NO_PICKS);
  const count = pickedCount(picks);
  const rows = tasteRows(picks);
  const set = (patch: Partial<TastePicks>) => setPicks((current) => ({ ...current, ...patch }));

  return (
    <div className="grid gap-6 lg:grid-cols-[3fr_2fr]">
      <div className="flex flex-col gap-6 rounded-card border border-line bg-bg p-7">
        <Group title="1 · Which colours feel like you?" label="Colour palette">
          {TASTE_PALETTES.map((palette, index) => (
            <button
              key={palette.label}
              type="button"
              aria-pressed={picks.palette === index}
              onClick={() => set({ palette: index })}
              className={`${option} flex min-w-32 flex-1 flex-col items-start gap-2 px-3 py-2.5 ${picks.palette === index ? on : off}`}
            >
              <span aria-hidden="true" className="flex gap-1">
                {palette.swatches.map((colour) => (
                  <span
                    key={colour}
                    className="size-5 rounded-md border border-black/10"
                    style={{ backgroundColor: colour }}
                  />
                ))}
              </span>
              {palette.label}
            </button>
          ))}
        </Group>
        <Group title="2 · Your usual size" label="Size">
          {TASTE_SIZES.map((size, index) => (
            <button
              key={size}
              type="button"
              aria-pressed={picks.size === index}
              onClick={() => set({ size: index })}
              className={`${option} min-w-16 flex-1 text-base ${picks.size === index ? on : off}`}
            >
              {size}
            </button>
          ))}
        </Group>
        <Group title="3 · A scent family you like" label="Scent family">
          {TASTE_SCENTS.map((scent, index) => (
            <button
              key={scent}
              type="button"
              aria-pressed={picks.scent === index}
              onClick={() => set({ scent: index })}
              className={`${option} min-w-28 flex-1 px-5 ${picks.scent === index ? on : off}`}
            >
              {scent}
            </button>
          ))}
        </Group>
      </div>

      <div className="flex flex-col gap-5 rounded-card border border-line bg-surface p-7">
        <div>
          <p className="text-sm text-muted">Preview</p>
          <p className="mt-1 text-xl font-semibold">{tasteHeading(picks)}</p>
        </div>
        <div
          role="progressbar"
          aria-label="Taste test progress"
          aria-valuemin={0}
          aria-valuemax={TASTE_TOTAL}
          aria-valuenow={count}
          aria-valuetext={`${count} of ${TASTE_TOTAL}`}
          className="flex gap-1.5"
        >
          {Array.from({ length: TASTE_TOTAL }, (_, index) => (
            <span
              key={index}
              className={`h-2 flex-1 rounded-sm transition-colors ${index < count ? "bg-signal" : "bg-line"}`}
            />
          ))}
        </div>
        <ul className="flex flex-col gap-3 text-sm">
          {rows.length === 0 ? (
            <li className="flex justify-between gap-3 border-b border-line pb-3">
              <span className="text-muted">Nothing yet</span>
              <span className="text-muted">Pick one on the left</span>
            </li>
          ) : (
            rows.map((row) => (
              <li key={row.label} className="flex justify-between gap-3 border-b border-line pb-3">
                <span className="text-muted">{row.label}</span>
                <span className="font-semibold">{row.value}</span>
              </li>
            ))
          )}
        </ul>
        <p className="text-sm text-muted" aria-live="polite">
          {tasteHint(picks)}
        </p>
        <Link href="/waitlist" className={`${buttonClass("primary")} mt-auto`}>
          Save it and join the waitlist
        </Link>
      </div>
    </div>
  );
}

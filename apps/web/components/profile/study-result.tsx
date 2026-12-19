"use client";

import { motion } from "motion/react";
import { staggerDelay, transitions, variants } from "@/lib/motion";
import { swatch } from "@/lib/colours";

/** The reveal stays under half a second: the stagger stops growing after the eighth swatch. */
const LAST_STAGGERED = 7;

export function Swatches({
  label,
  names,
  align = "center",
}: {
  label: string;
  names: string[];
  align?: "start" | "center";
}) {
  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-xs font-medium tracking-wide text-neutral-700 uppercase dark:text-neutral-300">
        {label}
      </h3>
      <ul className={`flex flex-wrap gap-2 ${align === "center" ? "justify-center" : ""}`}>
        {names.map((name, i) => (
          <motion.li
            key={name}
            data-swatch={name}
            variants={variants.reveal}
            initial="hidden"
            animate="show"
            transition={{ ...transitions.row, delay: staggerDelay(Math.min(i, LAST_STAGGERED)) }}
            className="flex items-center gap-1.5 rounded-full border border-neutral-300 bg-white py-0.5 pr-3 pl-0.5 text-xs text-neutral-900 dark:border-neutral-600 dark:bg-neutral-900 dark:text-neutral-100"
          >
            <span
              aria-hidden="true"
              className="size-5 rounded-full border border-black/15"
              style={{ backgroundColor: swatch(name) }}
            />
            <span>{name}</span>
          </motion.li>
        ))}
      </ul>
    </section>
  );
}

/** The season, the palette and the neutrals, with the choice to confirm, retake or change the answers. */
export function StudyResult({
  season,
  palette,
  neutrals,
  onConfirm,
  onRetake,
  onChangeAnswers,
  onKeep,
}: {
  season: string;
  palette: string[];
  neutrals: string[];
  onConfirm(): void;
  onRetake(): void;
  onChangeAnswers(): void;
  /** Offers to leave a saved season as it is (My Profile's dialog). */
  onKeep?: () => void;
}) {
  return (
    <div className="flex flex-col items-center gap-4 text-center">
      <h2 className="text-xl font-semibold text-neutral-900 dark:text-neutral-100">{season}</h2>
      <p className="text-sm text-neutral-700 dark:text-neutral-300">
        Measured, jewellery and tan answered. Is this you?
      </p>
      <Swatches label="Your colours" names={palette} />
      <Swatches label="Your neutrals" names={neutrals} />
      <div className="flex flex-wrap items-center justify-center gap-3">
        <button
          type="button"
          onClick={onConfirm}
          className="rounded-xl bg-neutral-900 px-4 py-2 text-sm font-medium text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 dark:bg-neutral-100 dark:text-neutral-900 dark:focus-visible:outline-neutral-100"
        >
          Yes, that&apos;s me
        </button>
        {onKeep && (
          <button
            type="button"
            onClick={onKeep}
            className="rounded-xl border border-neutral-700 px-4 py-2 text-sm text-neutral-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 dark:border-neutral-300 dark:text-neutral-100 dark:focus-visible:outline-neutral-100"
          >
            Keep my current season
          </button>
        )}
        <button
          type="button"
          onClick={onRetake}
          className="text-sm text-neutral-700 underline dark:text-neutral-300"
        >
          Retake the photo
        </button>
        <button
          type="button"
          onClick={onChangeAnswers}
          className="text-sm text-neutral-700 underline dark:text-neutral-300"
        >
          Change my answers
        </button>
      </div>
    </div>
  );
}

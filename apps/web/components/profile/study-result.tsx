"use client";

import { buttonClass } from "@/components/ui/button";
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
      <h3 className="text-xs font-medium tracking-wide text-muted uppercase">{label}</h3>
      <ul className={`flex flex-wrap gap-2 ${align === "center" ? "justify-center" : ""}`}>
        {names.map((name, i) => (
          <motion.li
            key={name}
            data-swatch={name}
            variants={variants.reveal}
            initial="hidden"
            animate="show"
            transition={{ ...transitions.row, delay: staggerDelay(Math.min(i, LAST_STAGGERED)) }}
            className="flex items-center gap-1.5 rounded-full border border-line bg-surface py-0.5 pr-3 pl-0.5 text-xs text-fg"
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
      <h2 className="text-xl font-semibold text-fg">{season}</h2>
      <p className="text-sm text-muted">Measured, jewellery and tan answered. Is this you?</p>
      <Swatches label="Your colours" names={palette} />
      <Swatches label="Your neutrals" names={neutrals} />
      <div className="flex flex-wrap items-center justify-center gap-3">
        <button type="button" onClick={onConfirm} className={buttonClass("primary")}>
          Yes, that&apos;s me
        </button>
        {onKeep && (
          <button type="button" onClick={onKeep} className={buttonClass("secondary")}>
            Keep my current season
          </button>
        )}
        <button type="button" onClick={onRetake} className={buttonClass("quiet", "sm")}>
          Retake the photo
        </button>
        <button type="button" onClick={onChangeAnswers} className={buttonClass("quiet", "sm")}>
          Change my answers
        </button>
      </div>
    </div>
  );
}

"use client";

import { motion } from "motion/react";
import { staggerDelay, transitions, variants } from "@/lib/motion";
import type { QuizDefinition, StyleResult } from "@/lib/style-quiz";

const button =
  "rounded-xl px-4 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:opacity-40 dark:focus-visible:outline-neutral-100";

const cap = (word: string) => word.charAt(0).toUpperCase() + word.slice(1);

/** The result: the main archetype(s) in a badge, a bar per archetype, the likes and avoids, and the three choices. */
export function ResultReveal({
  result,
  definition,
  busy,
  onReview,
  onConfirm,
  onExit,
}: {
  result: StyleResult;
  definition: QuizDefinition;
  busy: boolean;
  onReview(): void;
  onConfirm(): void;
  onExit(): void;
}) {
  const labels = new Map(
    definition.questions.flatMap((q) => q.options.map((o) => [o.id, o.label])),
  );
  const names = (ids: string[]) => ids.map((id) => labels.get(id) ?? id).join(", ");
  return (
    <div className="flex w-full flex-col items-center gap-6">
      <motion.div
        variants={variants.reveal}
        initial="hidden"
        animate="show"
        transition={transitions.card}
        className="rounded-2xl bg-neutral-800 px-8 py-4 text-center text-neutral-50 dark:bg-neutral-100 dark:text-neutral-900"
      >
        <p className="text-2xl font-semibold tracking-wide">
          {result.primary.map(cap).join(" + ")}
        </p>
        {result.secondary.length > 0 && (
          <p className="mt-1 text-xs opacity-75">
            with a touch of {result.secondary.map(cap).join(" and ")}
          </p>
        )}
      </motion.div>
      <ul className="flex w-full max-w-xl flex-col gap-2" aria-label="Your style scores">
        {result.affinities.map(({ archetype, percent }, i) => (
          <li
            key={archetype}
            className="grid grid-cols-[5.5rem_1fr_3rem] items-center gap-3 text-sm"
          >
            <span>{cap(archetype)}</span>
            <span
              role="progressbar"
              aria-label={cap(archetype)}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={percent}
              className="h-3 overflow-hidden rounded-full bg-neutral-200 dark:bg-neutral-800"
            >
              <motion.span
                className="block h-full rounded-full bg-neutral-800 dark:bg-neutral-100"
                initial={{ width: 0 }}
                animate={{ width: `${percent}%` }}
                transition={{ ...transitions.step, delay: staggerDelay(i) }}
              />
            </span>
            <span className="text-right text-neutral-600 dark:text-neutral-400">{percent}%</span>
          </li>
        ))}
      </ul>
      <dl className="flex w-full max-w-xl flex-col gap-2 text-sm">
        {result.liked.length > 0 && (
          <div className="flex gap-2">
            <dt className="w-16 font-medium">Likes</dt>
            <dd className="text-neutral-700 dark:text-neutral-300">{names(result.liked)}</dd>
          </div>
        )}
        {result.avoided.length > 0 && (
          <div className="flex gap-2">
            <dt className="w-16 font-medium">Avoids</dt>
            <dd className="text-neutral-700 dark:text-neutral-300">{names(result.avoided)}</dd>
          </div>
        )}
      </dl>
      <div className="flex flex-wrap justify-center gap-3">
        <button
          type="button"
          disabled={busy}
          onClick={onReview}
          className={`${button} border border-neutral-300 dark:border-neutral-700`}
        >
          Review answers
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onConfirm}
          className={`${button} bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900`}
        >
          {busy ? "Saving..." : "Confirm"}
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onExit}
          className={`${button} text-neutral-700 underline disabled:opacity-40 dark:text-neutral-300`}
        >
          Exit
        </button>
      </div>
    </div>
  );
}

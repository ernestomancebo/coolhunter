"use client";

import { Button } from "@/components/ui/button";
import { motion } from "motion/react";
import { staggerDelay, transitions, variants } from "@/lib/motion";
import type { QuizDefinition, StyleResult } from "@/lib/style-quiz";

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
        className="rounded-card bg-fg px-8 py-4 text-center text-bg"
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
              className="h-3 overflow-hidden rounded-full bg-raised"
            >
              <motion.span
                className="block h-full rounded-full bg-fg"
                initial={{ width: 0 }}
                animate={{ width: `${percent}%` }}
                transition={{ ...transitions.step, delay: staggerDelay(i) }}
              />
            </span>
            <span className="text-right text-muted">{percent}%</span>
          </li>
        ))}
      </ul>
      <dl className="grid w-full max-w-xl grid-cols-[max-content_1fr] gap-x-4 gap-y-2 text-sm">
        {result.liked.length > 0 && (
          <>
            <dt className="font-medium">Likes</dt>
            <dd className="text-muted">{names(result.liked)}</dd>
          </>
        )}
        {result.avoided.length > 0 && (
          <>
            <dt className="font-medium">Avoids</dt>
            <dd className="text-muted">{names(result.avoided)}</dd>
          </>
        )}
      </dl>
      <div className="flex flex-wrap justify-center gap-3">
        <Button disabled={busy} onClick={onReview}>
          Review answers
        </Button>
        <Button variant="primary" disabled={busy} onClick={onConfirm}>
          {busy ? "Saving..." : "Confirm"}
        </Button>
        <Button variant="quiet" disabled={busy} onClick={onExit}>
          Exit
        </Button>
      </div>
    </div>
  );
}

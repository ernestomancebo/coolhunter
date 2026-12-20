"use client";

import { motion } from "motion/react";
import { transitions } from "@/lib/motion";
import type { QuizAnswers, QuizQuestion } from "@/lib/style-quiz";
import { hasTile, QuizImage } from "./quiz-image";

const focus =
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 dark:focus-visible:outline-neutral-100";

/** "Pick 1 to 3" for a required question, "Optional. Pick up to 3" for the others. */
export function hintFor(question: QuizQuestion): string {
  return question.required
    ? `Pick ${Math.max(question.min_choices, 1)} to ${question.max_choices}`
    : `Optional. Pick up to ${question.max_choices}`;
}

const GROUPS: { prefix: string; title: string }[] = [
  { prefix: "colours", title: "Colours" },
  { prefix: "materials", title: "Materials" },
  { prefix: "silhouette", title: "Silhouettes" },
  { prefix: "aesthetics", title: "Aesthetics" },
];

/** One question's hint, its live counter and its options as cards, or as grouped chips for "avoid". */
export function QuestionStep({
  question,
  answers,
  disabled,
  onToggle,
}: {
  question: QuizQuestion;
  answers: QuizAnswers;
  disabled: boolean;
  onToggle(optionId: string): void;
}) {
  const picks = answers[question.id] ?? [];
  const full = picks.length >= question.max_choices;
  // What the shopper liked in the earlier questions cannot also be avoided.
  const liked = new Set(
    Object.entries(answers)
      .filter(([id]) => id !== question.id)
      .flatMap(([, ids]) => ids),
  );
  const chips = question.id === "avoid";
  return (
    <>
      <div className="flex flex-col items-center gap-1 text-sm text-neutral-600 dark:text-neutral-400">
        <p>{hintFor(question)}</p>
        <p aria-live="polite">
          {picks.length} of {question.max_choices} selected
        </p>
      </div>
      {chips ? (
        <div className="flex w-full max-w-3xl flex-col gap-4">
          {GROUPS.map(({ prefix, title }) => {
            const options = question.options.filter((o) => o.id.startsWith(`${prefix}.`));
            return (
              <div key={prefix} role="group" aria-label={title}>
                <p className="mb-2 text-xs font-medium uppercase tracking-wider text-neutral-600 dark:text-neutral-400">
                  {title}
                </p>
                <div className="flex flex-wrap gap-2">
                  {options.map((option) => {
                    const picked = picks.includes(option.id);
                    const locked = liked.has(option.id);
                    const off = !picked && (full || disabled);
                    return (
                      <motion.button
                        key={option.id}
                        type="button"
                        aria-pressed={picked}
                        disabled={locked || off}
                        onClick={() => onToggle(option.id)}
                        animate={{ y: picked ? -2 : 0 }}
                        transition={transitions.card}
                        className={`rounded-full px-3.5 py-1.5 text-sm ${focus} ${
                          picked
                            ? "bg-neutral-800 text-white dark:bg-neutral-100 dark:text-neutral-900"
                            : "bg-neutral-200 text-neutral-700 dark:bg-neutral-800 dark:text-neutral-300"
                        } ${locked ? "line-through opacity-40" : off ? "opacity-40" : ""}`}
                      >
                        {option.label}
                        {locked && <span className="sr-only"> (already picked as a like)</span>}
                      </motion.button>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="flex flex-wrap justify-center gap-4">
          {question.options.map((option) => {
            const picked = picks.includes(option.id);
            const off = !picked && (full || disabled);
            const tile = hasTile(option.id, option.label);
            return (
              <motion.button
                key={option.id}
                type="button"
                aria-pressed={picked}
                aria-disabled={off || undefined}
                onClick={() => (off ? undefined : onToggle(option.id))}
                animate={{ y: picked ? -6 : 0, scale: picked ? 1.04 : 1 }}
                whileHover={off ? undefined : { y: picked ? -6 : -3 }}
                whileTap={off ? undefined : { scale: 0.97 }}
                transition={transitions.card}
                className={`flex ${tile ? "w-28 sm:w-32" : "min-h-16 w-40 justify-center"} flex-col items-center gap-2 rounded-2xl p-2 text-sm shadow-md ${focus} ${
                  picked
                    ? "bg-neutral-800 text-white shadow-lg dark:bg-neutral-100 dark:text-neutral-900"
                    : "bg-neutral-200 text-neutral-600 dark:bg-neutral-800 dark:text-neutral-300"
                } ${off ? "cursor-not-allowed opacity-40" : ""}`}
              >
                <QuizImage optionId={option.id} label={option.label} />
                <span className="px-1 pb-1 text-center leading-tight">{option.label}</span>
              </motion.button>
            );
          })}
        </div>
      )}
    </>
  );
}

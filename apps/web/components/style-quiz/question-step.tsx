"use client";

import { motion } from "motion/react";
import { Tile } from "@/components/ui/tile";
import { transitions } from "@/lib/motion";
import type { QuizAnswers, QuizQuestion } from "@/lib/style-quiz";
import { hasTile, QuizImage } from "./quiz-image";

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
      <div className="flex flex-col items-center gap-1 text-sm text-muted">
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
                <p className="mb-2 text-xs font-medium uppercase tracking-wider text-muted">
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
                        className={`min-h-11 rounded-tile px-4 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg ${
                          picked ? "bg-fg text-bg" : "bg-raised text-fg"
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
              <Tile
                key={option.id}
                label={option.label}
                selected={picked}
                disabled={off}
                elevated
                onClick={() => onToggle(option.id)}
                className={`w-28 sm:w-32 ${tile ? "" : "min-h-16"}`}
                icon={<QuizImage optionId={option.id} label={option.label} />}
              />
            );
          })}
        </div>
      )}
    </>
  );
}

"use client";

import { motion } from "motion/react";
import type { ComponentType } from "react";
import { transitions } from "@/lib/motion";
import type { Jewellery, Tan } from "@/lib/study-flow";
import { Diamond, Fire, Medal, Question, Sun, SunHorizon } from "./icons";

export type QuizValue = { jewellery: Jewellery | null; tan: Tan | null };
type IconType = ComponentType<{ className?: string }>;

const JEWELLERY: { value: Jewellery; label: string; Icon: IconType; tint: string }[] = [
  { value: "gold", label: "Gold", Icon: Medal, tint: "text-amber-600" },
  { value: "silver", label: "Silver", Icon: Medal, tint: "text-neutral-400" },
  { value: "both", label: "Both", Icon: Diamond, tint: "" },
  { value: "unsure", label: "Not sure", Icon: Question, tint: "" },
];
const TAN: { value: Tan; label: string; Icon: IconType; tint: string }[] = [
  { value: "tans", label: "Tan", Icon: Sun, tint: "" },
  { value: "burns", label: "Burn", Icon: Fire, tint: "" },
  { value: "both", label: "Both", Icon: SunHorizon, tint: "" },
  { value: "unsure", label: "Not sure", Icon: Question, tint: "" },
];

function Row<T extends string>({
  row,
  question,
  cards,
  picked,
  onPick,
}: {
  row: string;
  question: string;
  cards: { value: T; label: string; Icon: IconType; tint: string }[];
  picked: T | null;
  onPick(next: T | null): void;
}) {
  return (
    <div className="flex flex-col gap-2 border-t border-dashed border-neutral-300 py-3 first:border-t-0 dark:border-neutral-700">
      <div className="font-semibold text-neutral-900 dark:text-neutral-100">{question}</div>
      <div data-row={row} role="group" aria-label={question} className="flex flex-wrap gap-3">
        {cards.map(({ value, label, Icon, tint }) => {
          const on = picked === value;
          return (
            <motion.button
              key={value}
              type="button"
              aria-pressed={on}
              onClick={() => onPick(on ? null : value)}
              animate={{ y: on ? -4 : 0, scale: on ? 1.04 : 1 }}
              whileTap={{ scale: 0.97 }}
              transition={transitions.card}
              className={`flex h-24 w-28 flex-col items-center justify-center gap-1.5 rounded-2xl text-sm shadow-md focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 dark:focus-visible:outline-neutral-100 ${
                on
                  ? "bg-neutral-800 font-semibold text-white dark:bg-neutral-100 dark:text-neutral-900"
                  : "bg-neutral-200 text-neutral-700 dark:bg-neutral-800 dark:text-neutral-300"
              }`}
            >
              <Icon className={`size-9 ${tint}`} />
              <span>{label}</span>
            </motion.button>
          );
        })}
      </div>
    </div>
  );
}

/** Two rows of cards, jewellery then tan. "Not sure" is an answer; clicking a picked card clears it. */
export function StudyQuiz({
  value,
  onChange,
  onDone,
  onRetake,
}: {
  value: QuizValue;
  onChange(next: QuizValue): void;
  onDone(): void;
  onRetake?: () => void;
}) {
  const ready = value.jewellery !== null && value.tan !== null;
  return (
    <div className="flex flex-col">
      <Row
        row="jewellery"
        question="Which jewellery suits you better?"
        cards={JEWELLERY}
        picked={value.jewellery}
        onPick={(jewellery) => onChange({ ...value, jewellery })}
      />
      <Row
        row="tan"
        question="In the sun, do you tan or burn?"
        cards={TAN}
        picked={value.tan}
        onPick={(tan) => onChange({ ...value, tan })}
      />
      <div className="mt-3 flex items-center justify-between gap-3">
        {onRetake ? (
          <button
            type="button"
            onClick={onRetake}
            className="text-sm text-neutral-700 underline dark:text-neutral-300"
          >
            Retake photo
          </button>
        ) : (
          <span />
        )}
        <button
          type="button"
          disabled={!ready}
          onClick={onDone}
          className="rounded-xl bg-neutral-900 px-4 py-2 text-sm font-medium text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:opacity-40 dark:bg-neutral-100 dark:text-neutral-900 dark:focus-visible:outline-neutral-100"
        >
          See my colours
        </button>
      </div>
    </div>
  );
}

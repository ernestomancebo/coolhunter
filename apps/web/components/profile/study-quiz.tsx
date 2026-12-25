"use client";

import { buttonClass } from "@/components/ui/button";
import { Tile } from "@/components/ui/tile";
import type { ComponentType } from "react";
import type { Jewellery, Tan } from "@/lib/study-flow";
import { Diamond, Fire, Medal, Question, Sun, SunHorizon } from "./icons";

export type QuizValue = { jewellery: Jewellery | null; tan: Tan | null };
type IconType = ComponentType<{ className?: string }>;

const JEWELLERY: { value: Jewellery; label: string; Icon: IconType; tint: string }[] = [
  { value: "gold", label: "Gold", Icon: Medal, tint: "text-warning" },
  { value: "silver", label: "Silver", Icon: Medal, tint: "text-muted" },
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
    <div className="flex flex-col gap-2 border-t border-dashed border-line py-3 first:border-t-0">
      <div className="font-semibold text-fg">{question}</div>
      <div data-row={row} role="group" aria-label={question} className="flex flex-wrap gap-3">
        {cards.map(({ value, label, Icon, tint }) => {
          const on = picked === value;
          return (
            <Tile
              key={value}
              label={label}
              icon={<Icon className={`size-9 ${tint}`} />}
              selected={on}
              elevated
              onClick={() => onPick(on ? null : value)}
              className="h-24 w-28"
            />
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
          <button type="button" onClick={onRetake} className={buttonClass("quiet", "sm")}>
            Retake photo
          </button>
        ) : (
          <span />
        )}
        <button type="button" disabled={!ready} onClick={onDone} className={buttonClass("primary")}>
          See my colours
        </button>
      </div>
    </div>
  );
}

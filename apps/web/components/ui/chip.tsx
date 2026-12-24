import type { ReactNode } from "react";

const tones = {
  outline: "border border-line-strong text-fg",
  muted: "bg-raised text-muted",
  match: "bg-match-soft text-match",
} as const;

/** A short label: a filter, a state or a tag. One line, never a sentence. */
export function Chip({
  tone = "outline",
  children,
}: {
  tone?: keyof typeof tones;
  children: ReactNode;
}) {
  return (
    <span
      className={`inline-flex max-w-full items-center truncate rounded-full px-3 py-1 text-xs ${tones[tone]}`}
    >
      {children}
    </span>
  );
}

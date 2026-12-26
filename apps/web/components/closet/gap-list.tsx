"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import type { Gap } from "@/lib/closet";

const AT_FIRST = 3;

/** The basics the closet lacks: three of them, then all. */
export function GapList({
  gaps,
  disabled,
  onHide,
}: {
  gaps: Gap[];
  disabled: boolean;
  onHide(role: string): void;
}) {
  const [all, setAll] = useState(false);
  if (!gaps.length) return null;
  return (
    <section className="flex flex-col items-start gap-3">
      <h2 className="text-lg font-semibold">Missing</h2>
      <ul className="flex w-full flex-col gap-3">
        {(all ? gaps : gaps.slice(0, AT_FIRST)).map((gap) => (
          <li
            key={gap.role}
            className="flex flex-wrap items-center justify-between gap-3 rounded-card bg-raised p-3 text-sm"
          >
            <span className="min-w-0">
              <span className="block font-medium">{gap.label}</span>
              <span className="text-muted">{gap.text}</span>
            </span>
            <Button
              aria-label={`I don't need this: ${gap.label}`}
              disabled={disabled}
              onClick={() => onHide(gap.role)}
            >
              I don&apos;t need this
            </Button>
          </li>
        ))}
      </ul>
      {!all && gaps.length > AT_FIRST && (
        <Button variant="quiet" onClick={() => setAll(true)}>
          See all
        </Button>
      )}
    </section>
  );
}

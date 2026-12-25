"use client";

import { motion } from "motion/react";
import type { ReactNode } from "react";
import { staggerDelay, transitions, variants } from "@/lib/motion";

/**
 * One card for every kind of result, so products and fragrances read as the same family:
 * media on top, then eyebrow, title (two lines at most), details, why it fits, and an action
 * pinned to the bottom so cards in a row end on the same line.
 */
export function ResultCard({
  index,
  media,
  ratio = "portrait",
  eyebrow,
  title,
  children,
  reasons = [],
  action,
}: {
  index: number;
  media?: ReactNode;
  ratio?: "portrait" | "wide";
  eyebrow?: string | null;
  title: string;
  children?: ReactNode;
  reasons?: string[];
  action?: ReactNode;
}) {
  return (
    <motion.li
      variants={variants.reveal}
      initial="hidden"
      animate="show"
      transition={{ ...transitions.row, delay: staggerDelay(index) }}
      className="flex flex-col overflow-hidden rounded-card border border-line bg-surface text-sm"
    >
      {media && (
        <div
          className={`${ratio === "portrait" ? "aspect-[4/5]" : "aspect-[2/1]"} w-full overflow-hidden bg-raised`}
        >
          {media}
        </div>
      )}
      <div className="flex flex-1 flex-col gap-2 p-4">
        {eyebrow && <p className="truncate text-xs text-muted">{eyebrow}</p>}
        <h3 className="line-clamp-2 text-base leading-snug font-semibold">{title}</h3>
        {children}
        {reasons.length > 0 && (
          <ul aria-label="Why it fits" className="flex flex-col gap-1">
            {reasons.slice(0, 3).map((reason) => (
              <li key={reason} className="flex gap-2 text-xs text-muted">
                <span
                  aria-hidden="true"
                  className="mt-1.5 size-1.5 shrink-0 rounded-full bg-match"
                />
                <span className="line-clamp-2">{reason}</span>
              </li>
            ))}
          </ul>
        )}
        {action && <div className="mt-auto pt-2">{action}</div>}
      </div>
    </motion.li>
  );
}

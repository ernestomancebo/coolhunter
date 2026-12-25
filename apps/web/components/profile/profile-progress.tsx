"use client";

import { motion } from "motion/react";
import type { MouseEvent } from "react";
import { staggerDelay, transitions } from "@/lib/motion";
import { nextMove, type ProfileProgress } from "@/lib/profile-progress";
import { scrollParent, scrollTo } from "@/lib/smooth-scroll";

/**
 * Glides to the row an in-page link names instead of jumping. Reduced motion, a missing target or a
 * modified click fall back to the browser's own jump. The hash is still set, and focus moves to the row
 * so keyboard and screen-reader users land where the page does.
 */
export function glideToAnchor(event: MouseEvent<HTMLAnchorElement>, anchor: string) {
  const target = document.getElementById(anchor);
  if (!target || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const parent = scrollParent(target);
  if (!parent || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  event.preventDefault();
  const margin = Number.parseFloat(getComputedStyle(target).scrollMarginTop) || 0;
  scrollTo(
    parent,
    parent.scrollTop +
      target.getBoundingClientRect().top -
      parent.getBoundingClientRect().top -
      margin,
    () => {
      target.tabIndex = -1;
      target.focus({ preventScroll: true });
    },
  );
  history.replaceState(null, "", `#${anchor}`);
}

/** The segmented bar: one segment per part, filling left to right on mount. Shared with the chat empty state. */
export function ProgressSegments({
  progress,
  className = "w-40",
}: {
  progress: ProfileProgress;
  className?: string;
}) {
  return (
    <ol
      role="progressbar"
      aria-label="Profile progress"
      aria-valuemin={0}
      aria-valuemax={progress.total}
      aria-valuenow={progress.done}
      aria-valuetext={`${progress.done} of ${progress.total}`}
      className={`flex gap-1 ${className}`}
    >
      {progress.parts.map((part, index) => (
        <motion.li
          key={part.key}
          data-done={part.done}
          initial={{ scaleX: 0 }}
          animate={{ scaleX: 1 }}
          transition={{ ...transitions.step, delay: staggerDelay(index) }}
          style={{ originX: 0 }}
          className={`h-1.5 flex-1 rounded-full ${part.done ? "bg-fg" : "bg-raised"}`}
        />
      ))}
    </ol>
  );
}

/** A segmented line and the parts still to do, each a link down to its row. Quiet once complete. */
export function ProfileProgressStrip({ progress }: { progress: ProfileProgress }) {
  const todo = progress.parts.filter((part) => !part.done);
  const next = nextMove(progress);
  return (
    <section aria-label="Profile progress" className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-4 text-sm">
        <p className="font-medium">
          {progress.complete
            ? "Your profile · complete"
            : `Your profile · ${progress.done} of ${progress.total}`}
        </p>
        <ProgressSegments progress={progress} />
      </div>
      {next && (
        <motion.a
          href={`#${next.anchor}`}
          onClick={(event) => glideToAnchor(event, next.anchor)}
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ ...transitions.step, delay: staggerDelay(progress.total) + 0.1 }}
          className="inline-flex min-h-11 w-fit items-center text-sm font-medium underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg"
        >
          Next: {next.label}
        </motion.a>
      )}
      {todo.length > 0 && (
        <ul aria-label="Still to do" className="flex flex-wrap gap-2">
          {todo.map((part) => (
            <li key={part.key}>
              <a
                href={`#${part.anchor}`}
                onClick={(event) => glideToAnchor(event, part.anchor)}
                className="inline-flex items-center rounded-full border border-line-strong px-3 py-1 text-xs hover:bg-raised focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg"
              >
                {part.label}
              </a>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

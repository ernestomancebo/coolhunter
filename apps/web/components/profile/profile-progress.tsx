"use client";

import { animate } from "motion/react";
import type { MouseEvent } from "react";
import type { ProfileProgress } from "@/lib/profile-progress";

/** The nearest ancestor that scrolls on y; the profile scrolls inside its own `<main>`, not the window. */
function scrollParent(el: HTMLElement): HTMLElement | null {
  for (let node = el.parentElement; node; node = node.parentElement) {
    if (
      /(auto|scroll)/.test(getComputedStyle(node).overflowY) &&
      node.scrollHeight > node.clientHeight
    )
      return node;
  }
  return null;
}

/**
 * Glides to the row an in-page link names instead of jumping. Reduced motion, a missing target or a
 * modified click fall back to the browser's own jump. The hash is still set, and focus moves to the row
 * so keyboard and screen-reader users land where the page does.
 */
export function glideToAnchor(event: MouseEvent<HTMLAnchorElement>, anchor: string) {
  const target = document.getElementById(anchor);
  if (!target || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const parent = scrollParent(target);
  if (reduced || !parent) return;
  event.preventDefault();
  const margin = Number.parseFloat(getComputedStyle(target).scrollMarginTop) || 0;
  const to =
    parent.scrollTop +
    target.getBoundingClientRect().top -
    parent.getBoundingClientRect().top -
    margin;
  const max = parent.scrollHeight - parent.clientHeight;
  animate(parent.scrollTop, Math.min(Math.max(to, 0), max), {
    duration: 0.6,
    ease: [0.32, 0.72, 0, 1],
    onUpdate: (y) => {
      parent.scrollTop = y;
    },
    onComplete: () => {
      target.tabIndex = -1;
      target.focus({ preventScroll: true });
    },
  });
  history.replaceState(null, "", `#${anchor}`);
}

/** A segmented line and the parts still to do, each a link down to its row. Quiet once complete. */
export function ProfileProgressStrip({ progress }: { progress: ProfileProgress }) {
  const todo = progress.parts.filter((part) => !part.done);
  return (
    <section aria-label="Profile progress" className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-4 text-sm">
        <p className="font-medium">
          {progress.complete ? "Profile complete" : `${progress.done} of ${progress.total} done`}
        </p>
        <ol
          role="progressbar"
          aria-label="Profile progress"
          aria-valuemin={0}
          aria-valuemax={progress.total}
          aria-valuenow={progress.done}
          aria-valuetext={`${progress.done} of ${progress.total} done`}
          className="flex w-40 gap-1"
        >
          {progress.parts.map((part) => (
            <li
              key={part.key}
              data-done={part.done}
              className={`h-1.5 flex-1 rounded-full ${part.done ? "bg-fg" : "bg-raised"}`}
            />
          ))}
        </ol>
      </div>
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

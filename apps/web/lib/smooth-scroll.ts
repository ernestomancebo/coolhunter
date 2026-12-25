import { animate } from "motion/react";

/** The nearest ancestor that scrolls on y; the dashboard pages scroll inside their own `<main>`, not the window. */
export function scrollParent(el: HTMLElement): HTMLElement | null {
  for (let node = el.parentElement; node; node = node.parentElement) {
    if (
      /(auto|scroll)/.test(getComputedStyle(node).overflowY) &&
      node.scrollHeight > node.clientHeight
    )
      return node;
  }
  return null;
}

const reduced = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Eases a scroll container to `to` (clamped); reduced motion jumps. */
export function scrollTo(parent: HTMLElement, to: number, onComplete?: () => void) {
  const max = parent.scrollHeight - parent.clientHeight;
  const target = Math.min(Math.max(to, 0), max);
  if (reduced()) {
    parent.scrollTop = target;
    onComplete?.();
    return;
  }
  animate(parent.scrollTop, target, {
    duration: 0.6,
    ease: [0.32, 0.72, 0, 1],
    onUpdate: (y) => {
      parent.scrollTop = y;
    },
    onComplete,
  });
}

/**
 * Scrolls just enough, smoothly, for `el` to sit fully in view with `gap` px to spare; an element
 * taller than the view lines its top up instead. Nothing moves if it already fits.
 */
export function revealInView(el: HTMLElement, gap = 16) {
  const parent = scrollParent(el);
  if (!parent) return;
  const box = el.getBoundingClientRect();
  const view = parent.getBoundingClientRect();
  const above = box.top - view.top - gap;
  const below = box.bottom - view.bottom + gap;
  if (above < 0) scrollTo(parent, parent.scrollTop + above);
  else if (below > 0) scrollTo(parent, parent.scrollTop + Math.min(below, above));
}

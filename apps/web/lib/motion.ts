import type { Transition, Variants } from "motion/react";

/** Every transition is a tween with a numeric duration in seconds, at most 0.4. Nothing waits for an animation. */
export const transitions = {
  step: { duration: 0.25, ease: "easeOut" },
  card: { duration: 0.3, ease: [0.34, 1.3, 0.64, 1] },
  row: { duration: 0.2, ease: "easeInOut" },
  dialog: { duration: 0.2, ease: "easeOut" },
  picker: { duration: 0.25, ease: "easeInOut" },
  /** The results panel sliding in beside the chat, or over it on mobile. */
  panel: { duration: 0.3, ease: "easeOut" },
} satisfies Record<string, Transition>;

export const variants = {
  step: {
    enter: (direction: number = 1) => ({ x: direction * 24, opacity: 0 }),
    center: { x: 0, opacity: 1 },
    exit: (direction: number = 1) => ({ x: direction * -24, opacity: 0 }),
  },
  reveal: {
    hidden: { opacity: 0, scale: 0.9 },
    show: { opacity: 1, scale: 1 },
  },
  // The consuming picker element must set `overflow-hidden whitespace-nowrap` (owned by the picker component).
  picker: {
    closed: { width: 0, opacity: 0 },
    open: { width: "auto", opacity: 1 },
  },
  // The desktop results pane: it opens from zero width, so the chat gives up its space smoothly.
  // The consuming element sets `overflow-hidden` and a fixed-width child.
  panel: {
    closed: { width: 0, opacity: 0 },
    open: { width: "auto", opacity: 1 },
  },
  // The mobile results view rises over the chat.
  sheet: {
    closed: { y: 24, opacity: 0 },
    open: { y: 0, opacity: 1 },
  },
} satisfies Record<string, Variants>;

/** Delay for the nth item of a staggered reveal, capped so the whole reveal stays short. */
export function staggerDelay(index: number): number {
  return Math.min(index * 0.04, 0.4);
}

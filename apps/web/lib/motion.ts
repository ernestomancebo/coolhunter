import type { Transition, Variants } from "motion/react";

/** Every duration here is in seconds and at most 0.4. Nothing waits for an animation. */
export const transitions = {
  step: { duration: 0.25, ease: "easeOut" },
  card: { type: "spring", visualDuration: 0.3, bounce: 0.2 },
  row: { duration: 0.2, ease: "easeInOut" },
  dialog: { duration: 0.2, ease: "easeOut" },
  picker: { duration: 0.25, ease: "easeInOut" },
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
  picker: {
    closed: { width: 0, opacity: 0 },
    open: { width: "auto", opacity: 1 },
  },
} satisfies Record<string, Variants>;

/** Delay for the nth item of a staggered reveal, capped so the whole reveal stays short. */
export function staggerDelay(index: number): number {
  return Math.min(index * 0.04, 0.4);
}

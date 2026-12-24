"use client";

import { motion } from "motion/react";
import type { HTMLAttributes } from "react";

/**
 * The one "something here is waiting for you" sign: an amber dot with a soft ring that pulses
 * twice and then rests, so it draws the eye once and never nags. Reduced motion (MotionConfig)
 * turns the pulse off; the dot itself stays, so the signal never depends on motion.
 */
export function AttentionDot(props: HTMLAttributes<HTMLSpanElement>) {
  return (
    <span aria-hidden="true" className="relative inline-flex size-2 shrink-0" {...props}>
      <motion.span
        className="absolute inset-0 rounded-full bg-signal"
        initial={{ scale: 1, opacity: 0.6 }}
        animate={{ scale: 3, opacity: 0 }}
        transition={{ duration: 1.2, ease: "easeOut", repeat: 1, repeatDelay: 0.4 }}
      />
      <span className="relative size-2 rounded-full bg-signal" />
    </span>
  );
}

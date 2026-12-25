"use client";

import { motion, useReducedMotion } from "motion/react";
import { staggerDelay, transitions, variants } from "@/lib/motion";
import { type ProfileProgress, nextMove, partHref } from "@/lib/profile-progress";

/** The six profile parts as links: done (check), next (first undone, signal border), to do. */
export function ProfileCards({ progress }: { progress: ProfileProgress }) {
  const reduced = useReducedMotion();
  const next = nextMove(progress)?.key;
  return (
    <ul aria-label="Profile parts" className="grid grid-cols-2 gap-2 sm:grid-cols-3">
      {progress.parts.map((part, index) => {
        const state = part.done ? "done" : part.key === next ? "next" : "todo";
        return (
          <motion.li
            key={part.key}
            variants={variants.reveal}
            initial="hidden"
            animate="show"
            transition={{ ...transitions.card, delay: staggerDelay(index) }}
          >
            <a
              href={partHref(part.key)}
              data-state={state}
              aria-current={state === "next" ? "step" : undefined}
              className={`flex min-h-11 items-center justify-between gap-2 rounded-tile border px-3 py-2 text-left text-sm hover:bg-raised focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg ${
                state === "next" ? "border-signal text-fg" : "border-line"
              } ${state === "todo" ? "text-muted" : "text-fg"}`}
            >
              <span>{part.label}</span>
              {part.done && (
                <>
                  <span className="sr-only">Done</span>
                  <svg aria-hidden viewBox="0 0 16 16" width={18} height={18} fill="none">
                    <motion.path
                      d="M3 8.5l3.2 3.2L13 4.8"
                      stroke="currentColor"
                      strokeWidth={1.8}
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      initial={{ pathLength: reduced ? 1 : 0 }}
                      animate={{ pathLength: 1 }}
                      transition={transitions.step}
                    />
                  </svg>
                </>
              )}
              {state === "next" && (
                <span className="rounded-tile border border-signal px-1.5 text-xs">Next</span>
              )}
            </a>
          </motion.li>
        );
      })}
    </ul>
  );
}

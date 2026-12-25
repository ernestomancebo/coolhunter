"use client";

import { motion } from "motion/react";
import { CheckCircle } from "@/components/profile/icons";
import { staggerDelay, transitions, variants } from "@/lib/motion";
import { type ProfileProgress, nextMove, partHref } from "@/lib/profile-progress";

/** The six profile parts as links: done (check), next (first undone, signal border), to do. */
export function ProfileCards({ progress }: { progress: ProfileProgress }) {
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
              className={`flex min-h-11 items-center justify-between gap-2 rounded-tile border px-3 py-2 text-left text-sm hover:bg-raised focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg ${
                state === "next" ? "border-signal text-fg" : "border-line"
              } ${state === "todo" ? "text-muted" : "text-fg"}`}
            >
              <span>{part.label}</span>
              {part.done && (
                <span aria-label="Done" role="img" className="text-fg">
                  <CheckCircle aria-hidden size={18} />
                </span>
              )}
            </a>
          </motion.li>
        );
      })}
    </ul>
  );
}

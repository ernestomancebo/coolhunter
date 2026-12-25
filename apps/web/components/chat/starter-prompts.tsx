"use client";

import { ThreadPrimitive } from "@assistant-ui/react";
import { motion } from "motion/react";
import { staggerDelay, transitions } from "@/lib/motion";

/** Click-to-send prompts, fading in after the cards. Needs the chat runtime, so render it inside a thread. */
export function StarterPrompts({ prompts }: { prompts: string[] }) {
  if (prompts.length === 0) return null;
  return (
    <motion.ul
      aria-label="Try asking"
      className="flex flex-wrap justify-center gap-2"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ ...transitions.step, delay: staggerDelay(6) + 0.1 }}
    >
      {prompts.map((text) => (
        <li key={text}>
          <ThreadPrimitive.Suggestion
            prompt={text}
            send
            className="min-h-11 rounded-tile border border-line px-3 py-2 text-left text-sm text-fg hover:bg-raised focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg"
          >
            {text}
          </ThreadPrimitive.Suggestion>
        </li>
      ))}
    </motion.ul>
  );
}

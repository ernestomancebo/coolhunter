"use client";

import { motion } from "motion/react";
import { useState } from "react";
import { DEMO_SCENES } from "@/lib/landing-demo";
import { transitions } from "@/lib/motion";

/**
 * A looping example conversation for the hero, over the photo. It is labelled
 * "Example conversation": the products are invented. Picking a chip swaps the
 * conversation; the first paint is the plain settled state.
 */
export function ChatDemo() {
  const [index, setIndex] = useState(0);
  const [touched, setTouched] = useState(false);
  const scene = DEMO_SCENES[index];
  if (!scene) return null;

  return (
    <div className="flex flex-col gap-4 rounded-card border border-white/15 bg-black/65 p-5 text-white backdrop-blur-md">
      <div className="flex items-center justify-between gap-3">
        <span className="text-sm font-semibold">Your personal shopper</span>
        <span className="rounded-full border border-white/25 px-2.5 py-1 text-xs text-white/80">
          Example conversation
        </span>
      </div>
      <motion.div
        key={scene.id}
        initial={touched ? { opacity: 0, y: 8 } : false}
        animate={{ opacity: 1, y: 0 }}
        transition={transitions.step}
        className="flex flex-col gap-4"
        aria-live="polite"
      >
        <p className="max-w-[85%] self-end rounded-card bg-white px-4 py-3 text-sm text-neutral-900">
          {scene.ask}
        </p>
        <p className="max-w-[92%] text-sm leading-relaxed">{scene.reply}</p>
        <ul className="grid grid-cols-3 gap-3">
          {scene.cards.map((card) => (
            <li
              key={card.name}
              className="flex min-w-0 flex-col gap-2 rounded-tile border border-white/15 bg-black/40 p-2.5"
            >
              <div
                aria-hidden="true"
                className="aspect-[4/3] rounded-lg"
                style={{ backgroundColor: card.tint }}
              />
              <p className="text-sm leading-snug font-semibold">{card.name}</p>
              <p className="text-xs text-white/75">{card.sub}</p>
              <ul className="flex flex-col gap-1">
                {card.why.map((reason) => (
                  <li key={reason} className="text-xs leading-snug text-emerald-300">
                    <span aria-hidden="true">✓ </span>
                    {reason}
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      </motion.div>
      <div role="group" aria-label="Try an example" className="flex flex-wrap gap-2">
        {DEMO_SCENES.map((item, position) => (
          <button
            key={item.id}
            type="button"
            aria-pressed={position === index}
            onClick={() => {
              setTouched(true);
              setIndex(position);
            }}
            className={`min-h-11 rounded-full border px-4 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white ${
              position === index
                ? "border-white bg-white text-neutral-900"
                : "border-white/40 text-white hover:bg-white/10"
            }`}
          >
            {item.chip}
          </button>
        ))}
      </div>
    </div>
  );
}

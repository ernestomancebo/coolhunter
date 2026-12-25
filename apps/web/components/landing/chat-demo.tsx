"use client";

import { ImageSquare } from "@phosphor-icons/react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import { ART_PAPER, GarmentArt } from "@/components/landing/garment-art";
import { DEMO_SCENES } from "@/lib/landing-demo";
import { staggerDelay, transitions, variants } from "@/lib/motion";

/**
 * An example conversation laid out like the real chat: a raised user bubble, a
 * plain reply, result cards in the app's card style, the starter prompts and the
 * composer. The products are invented and labelled "Example". Picking a prompt
 * swaps the conversation; the first paint is the plain settled state.
 */
export function ChatDemo({ initial = 0 }: { initial?: number }) {
  const [index, setIndex] = useState(initial);
  const [touched, setTouched] = useState(false);
  const scene = DEMO_SCENES[index];
  if (!scene) return null;

  return (
    <div className="mx-auto w-full max-w-3xl overflow-hidden rounded-card border border-line bg-bg text-sm shadow-sm">
      <div className="flex items-center justify-between gap-3 border-b border-line px-5 py-3">
        <span className="font-medium text-muted">Your personal shopper</span>
        <span className="shrink-0 rounded-tile border border-line px-2 py-0.5 text-xs whitespace-nowrap text-muted">
          Example<span className="hidden sm:inline"> conversation</span>
        </span>
      </div>

      <AnimatePresence mode="wait">
        <motion.div
          key={scene.id}
          exit={{ opacity: 0 }}
          transition={transitions.row}
          aria-live="polite"
          className="flex flex-col gap-4 px-5 py-6"
        >
          <motion.p
            initial={touched ? { opacity: 0, x: 16 } : false}
            animate={{ opacity: 1, x: 0 }}
            transition={transitions.step}
            className="ml-auto max-w-[80%] rounded-card bg-raised px-4 py-3"
          >
            {scene.ask}
          </motion.p>
          <motion.p
            initial={touched ? { opacity: 0, y: 6 } : false}
            animate={{ opacity: 1, y: 0 }}
            transition={{ ...transitions.step, delay: 0.15 }}
            className="max-w-[90%]"
          >
            {scene.reply}
          </motion.p>
          {scene.swatches?.map((group) => (
            <section key={group.label} className="flex flex-col gap-2">
              <h3 className="text-xs font-medium tracking-wide text-muted uppercase">
                {group.label}
              </h3>
              <ul className="flex flex-wrap gap-2">
                {group.colours.map((colour, position) => (
                  <motion.li
                    key={colour.name}
                    variants={variants.reveal}
                    initial={touched ? "hidden" : false}
                    animate="show"
                    transition={{ ...transitions.row, delay: 0.3 + staggerDelay(position) }}
                    className="flex items-center gap-1.5 rounded-full border border-line bg-surface py-0.5 pr-3 pl-0.5 text-xs text-fg"
                  >
                    <span
                      aria-hidden="true"
                      className="size-5 rounded-full border border-black/15"
                      style={{ backgroundColor: colour.hex }}
                    />
                    <span>{colour.name}</span>
                  </motion.li>
                ))}
              </ul>
            </section>
          ))}
          <ul className="grid gap-3 sm:grid-cols-3">
            {scene.cards.map((card, position) => (
              <motion.li
                key={card.name}
                variants={variants.reveal}
                initial={touched ? "hidden" : false}
                animate="show"
                transition={{ ...transitions.card, delay: 0.3 + staggerDelay(position) }}
                className="flex overflow-hidden rounded-card border border-line bg-surface sm:flex-col"
              >
                <div
                  className="w-20 shrink-0 p-2 sm:aspect-[5/3] sm:w-full sm:p-3"
                  style={{ backgroundColor: ART_PAPER }}
                >
                  <GarmentArt art={card.art} tint={card.tint} />
                </div>
                <div className="flex min-w-0 flex-col gap-1.5 p-3">
                  <p className="truncate text-xs text-muted">{card.sub}</p>
                  <h3 className="text-sm leading-snug font-semibold">{card.name}</h3>
                  <ul aria-label="Why it fits" className="flex flex-col gap-1">
                    {card.why.map((reason) => (
                      <li key={reason} className="flex gap-2 text-xs text-muted">
                        <span
                          aria-hidden="true"
                          className="mt-1.5 size-1.5 shrink-0 rounded-full bg-match"
                        />
                        <span>{reason}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </motion.li>
            ))}
          </ul>
        </motion.div>
      </AnimatePresence>

      <div className="flex flex-col gap-3 border-t border-line px-5 py-4">
        <ul aria-label="Try an example" className="flex flex-wrap gap-2">
          {DEMO_SCENES.map((item, position) => (
            <li key={item.id}>
              <button
                type="button"
                aria-pressed={position === index}
                onClick={() => {
                  setTouched(true);
                  setIndex(position);
                }}
                className={`relative min-h-11 rounded-tile border px-3 py-2 text-left text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg ${
                  position === index ? "border-fg text-bg" : "border-line text-fg hover:bg-raised"
                }`}
              >
                {position === index && (
                  <motion.span
                    layoutId="demo-prompt"
                    transition={transitions.picker}
                    aria-hidden="true"
                    className="absolute inset-0 rounded-tile bg-fg"
                  />
                )}
                <span className="relative">{item.chip}</span>
              </button>
            </li>
          ))}
        </ul>
        {/* the real composer, drawn for show: the examples above are what the visitor can try */}
        <div
          aria-hidden="true"
          className="flex items-center gap-2 rounded-card border border-line-strong p-2"
        >
          <span className="inline-flex min-h-9 items-center gap-2 rounded-tile border border-line-strong px-4 text-sm font-medium">
            <ImageSquare size={20} className="shrink-0" />
            Photo
          </span>
          <span className="flex-1 truncate px-2 text-muted">
            Tell me your sizes, or ask for a colour study
          </span>
          <span className="inline-flex min-h-9 items-center rounded-tile bg-fg px-4 text-sm font-medium text-bg opacity-40">
            Send
          </span>
        </div>
      </div>
    </div>
  );
}

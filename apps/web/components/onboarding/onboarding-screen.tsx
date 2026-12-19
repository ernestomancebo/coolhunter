"use client";

import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, type ReactNode } from "react";
import { STEPS } from "@/lib/onboarding";
import type { FlowActions, FlowState } from "@/lib/onboarding-controller";
import { transitions, variants } from "@/lib/motion";
import { HEADINGS, StepBody } from "./onboarding-steps";

const button =
  "rounded-xl px-4 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:opacity-40 dark:focus-visible:outline-neutral-100";

/** The full-screen frame: progress, a heading and body that slide between steps, Back, Next and Skip. */
export function OnboardingScreen({
  state,
  actions,
  colour,
}: {
  state: FlowState;
  actions: FlowActions;
  colour: ReactNode;
}) {
  const index = STEPS.indexOf(state.step);
  const percent = ((index + 1) / STEPS.length) * 100;
  // Focus follows the step: the new heading takes it on a change, never on first mount.
  const heading = useRef<HTMLHeadingElement | null>(null);
  const mounted = useRef(false);
  useEffect(() => {
    if (mounted.current) heading.current?.focus({ preventScroll: true });
    mounted.current = true;
  }, [state.step]);
  const last = index === STEPS.length - 1;
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex flex-col gap-3 px-4 pt-4 sm:px-8">
        <div className="flex items-center justify-between gap-3">
          <p className="text-sm text-neutral-700 dark:text-neutral-300">
            Step {index + 1} of {STEPS.length}
          </p>
          <button
            type="button"
            disabled={state.recording !== null}
            onClick={actions.skip}
            className={`${button} text-neutral-700 underline dark:text-neutral-300`}
          >
            Skip to dashboard
          </button>
        </div>
        <div
          role="progressbar"
          aria-label="Onboarding progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          aria-valuetext={`Step ${index + 1} of ${STEPS.length}`}
          className="h-1.5 w-full overflow-hidden rounded-full bg-neutral-200 dark:bg-neutral-800"
        >
          <motion.div
            className="h-full rounded-full bg-neutral-800 dark:bg-neutral-100"
            initial={false}
            animate={{ width: `${percent}%` }}
            transition={transitions.step}
          />
        </div>
      </header>
      <main className="relative mx-auto flex w-full max-w-3xl flex-1 flex-col justify-center overflow-x-hidden px-4 py-8 sm:px-8">
        <AnimatePresence mode="popLayout" initial={false} custom={state.direction}>
          <motion.section
            key={state.step}
            custom={state.direction}
            variants={variants.step}
            initial="enter"
            animate="center"
            exit="exit"
            transition={transitions.step}
            className="flex flex-col items-center gap-8"
          >
            <h1
              tabIndex={-1}
              ref={(node) => {
                if (node) heading.current = node;
              }}
              className="text-center text-2xl font-semibold outline-none"
            >
              {HEADINGS[state.step]}
            </h1>
            <StepBody state={state} actions={actions} colour={colour} />
          </motion.section>
        </AnimatePresence>
        <AnimatePresence>
          {state.notice && (
            <motion.p
              role="status"
              aria-live="polite"
              initial={{ opacity: 0, y: 16 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 16 }}
              transition={transitions.dialog}
              className="fixed bottom-24 left-1/2 z-10 -translate-x-1/2 rounded-xl bg-neutral-900 px-5 py-3 text-sm font-medium text-white shadow-lg dark:bg-neutral-100 dark:text-neutral-900"
            >
              {state.notice}
            </motion.p>
          )}
        </AnimatePresence>
        {state.error && (
          <p role="alert" className="mt-6 text-center text-sm text-red-700 dark:text-red-400">
            {state.error}
          </p>
        )}
      </main>
      <footer className="flex items-center justify-between px-4 pb-6 sm:px-8">
        <button
          type="button"
          disabled={index === 0}
          onClick={actions.back}
          className={`${button} border border-neutral-300 dark:border-neutral-700`}
        >
          Back
        </button>
        <button
          type="button"
          onClick={actions.next}
          className={`${button} bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900`}
        >
          {last ? "Finish" : "Next"}
        </button>
      </footer>
    </div>
  );
}

"use client";

import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { STEPS } from "@/lib/onboarding";
import type { FlowActions, FlowState } from "@/lib/onboarding-controller";
import { transitions, variants } from "@/lib/motion";
import { HEADINGS, StepBody } from "./onboarding-steps";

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
  const [confirmingSkip, setConfirmingSkip] = useState(false);
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex flex-col gap-3 px-4 pt-4 sm:px-8">
        <div className="flex items-center justify-between gap-3">
          <p className="text-sm text-muted">
            Step {index + 1} of {STEPS.length}
          </p>
          <Button
            variant="quiet"
            size="sm"
            disabled={state.recording !== null}
            onClick={() => setConfirmingSkip(true)}
          >
            Skip to dashboard
          </Button>
        </div>
        <div
          role="progressbar"
          aria-label="Onboarding progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          aria-valuetext={`Step ${index + 1} of ${STEPS.length}`}
          className="h-1.5 w-full overflow-hidden rounded-full bg-raised"
        >
          <motion.div
            className="h-full rounded-full bg-fg"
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
              className="fixed bottom-24 left-1/2 z-10 -translate-x-1/2 rounded-tile bg-fg px-5 py-3 text-sm font-medium text-bg shadow-lg"
            >
              {state.notice}
            </motion.p>
          )}
        </AnimatePresence>
        {state.error && (
          <p role="alert" className="mt-6 text-center text-sm text-danger">
            {state.error}
          </p>
        )}
      </main>
      <footer className="flex items-center justify-between px-4 pb-6 sm:px-8">
        <Button disabled={index === 0} onClick={actions.back}>
          Back
        </Button>
        <Button variant="primary" onClick={actions.next}>
          {last ? "Finish" : "Next"}
        </Button>
      </footer>
      {confirmingSkip && (
        <ConfirmDialog
          title="Skip setting up your profile?"
          detail={`You are on step ${index + 1} of ${STEPS.length}.`}
          confirmLabel="Skip for now"
          cancelLabel="Keep setting up"
          onCancel={() => setConfirmingSkip(false)}
          onConfirm={() => {
            setConfirmingSkip(false);
            actions.skip();
          }}
        >
          Nothing you have entered is lost. You can finish the rest any time from My Profile, and
          the shopper will ask for what it needs in the chat.
        </ConfirmDialog>
      )}
    </div>
  );
}

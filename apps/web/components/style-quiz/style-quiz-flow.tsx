"use client";

import { AnimatePresence, motion } from "motion/react";
import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { transitions, variants } from "@/lib/motion";
import type { QuizDefinition } from "@/lib/style-quiz";
import { useStyleQuiz } from "@/lib/use-style-quiz";
import { QuestionStep } from "./question-step";
import { ResultReveal } from "./result-reveal";

const button =
  "rounded-xl px-4 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:opacity-40 dark:focus-visible:outline-neutral-100";

/** How long "Style saved" shows before the profile replaces the quiz. */
const SAVED_MS = 1200;

/** The full-screen style quiz, framed like onboarding: progress, a question that slides, Back and Next. */
export function StyleQuizFlow({ definition }: { definition: QuizDefinition }) {
  const router = useRouter();
  const { state, controller } = useStyleQuiz(definition);
  const total = definition.questions.length;
  const result = state.phase === "result" || state.phase === "saved";
  const question = definition.questions[state.index]!;
  const percent = result ? 100 : ((state.index + 1) / total) * 100;
  const label = result ? "Your result" : `Question ${state.index + 1} of ${total}`;
  const key = result ? "result" : question.id;

  // Focus follows the step: the new heading takes it on a change, never on first mount.
  const heading = useRef<HTMLHeadingElement | null>(null);
  const mounted = useRef(false);
  useEffect(() => {
    if (mounted.current) heading.current?.focus({ preventScroll: true });
    mounted.current = true;
  }, [key]);

  useEffect(() => {
    if (state.phase === "exited") {
      router.replace("/profile");
      return;
    }
    if (state.phase !== "saved") return;
    const timer = setTimeout(() => router.replace("/profile"), SAVED_MS);
    return () => clearTimeout(timer);
  }, [state.phase, router]);

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex flex-col gap-3 px-4 pt-4 sm:px-8">
        <div className="flex items-center justify-between gap-3">
          <p className="text-sm text-neutral-700 dark:text-neutral-300">{label}</p>
          <button
            type="button"
            disabled={state.busy && state.phase === "result"}
            onClick={controller.exit}
            className={`${button} text-neutral-700 underline disabled:opacity-40 dark:text-neutral-300`}
          >
            Exit
          </button>
        </div>
        <div
          role="progressbar"
          aria-label="Style quiz progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          aria-valuetext={label}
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
            key={key}
            custom={state.direction}
            variants={variants.step}
            initial="enter"
            animate="center"
            exit="exit"
            transition={transitions.step}
            className="flex flex-col items-center gap-6"
          >
            <h1
              tabIndex={-1}
              ref={(node) => {
                if (node) heading.current = node;
              }}
              className="text-center text-2xl font-semibold outline-none"
            >
              {result ? "Your style" : question.prompt}
            </h1>
            {result && state.result ? (
              <ResultReveal
                result={state.result}
                definition={definition}
                busy={state.busy || state.phase === "saved"}
                onReview={controller.review}
                onConfirm={controller.confirm}
                onExit={controller.exit}
              />
            ) : (
              <QuestionStep
                question={question}
                answers={state.answers}
                disabled={state.busy}
                onToggle={(optionId) => controller.toggle(question.id, optionId)}
              />
            )}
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
      {!result && (
        <footer className="flex items-center justify-between px-4 pb-6 sm:px-8">
          <button
            type="button"
            disabled={state.index === 0 || state.busy}
            onClick={controller.back}
            className={`${button} border border-neutral-300 dark:border-neutral-700`}
          >
            Back
          </button>
          <button
            type="button"
            disabled={!controller.canNext() || state.busy}
            onClick={controller.next}
            className={`${button} bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900`}
          >
            {state.busy ? "Working..." : controller.nextLabel()}
          </button>
        </footer>
      )}
    </div>
  );
}

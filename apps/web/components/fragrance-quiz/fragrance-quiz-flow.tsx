"use client";
import { AnimatePresence, motion } from "motion/react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { Modal } from "@/components/modal";
import type { FragranceDefinition } from "@/lib/fragrance-quiz";
import { transitions, variants } from "@/lib/motion";
import { useFragranceQuiz } from "@/lib/use-fragrance-quiz";
import { FavoriteSearch } from "./favorite-search";
import { FragranceOptions } from "./question-step";
import { FragranceResult } from "./result-reveal";
const button =
  "rounded-xl px-4 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-40";
export function FragranceQuizFlow({ definition }: { definition: FragranceDefinition }) {
  const router = useRouter();
  const { state, controller } = useFragranceQuiz(definition);
  const [exitOpen, setExitOpen] = useState(false);
  const exitTitle = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const mounted = useRef(false);
  const result = state.phase === "result" || state.phase === "saved";
  const question = definition.questions[state.index]!;
  const key = result ? "result" : question.id;
  const label = result
    ? "Your fragrance profile"
    : `Question ${state.index + 1} of ${definition.questions.length}`;
  const percent = result ? 100 : ((state.index + 1) / definition.questions.length) * 100;
  useEffect(() => {
    if (mounted.current) heading.current?.focus({ preventScroll: true });
    mounted.current = true;
  }, [key]);
  useEffect(() => {
    if (state.phase === "exited" || state.phase === "saved") {
      router.replace("/profile");
      router.refresh();
    }
  }, [state.phase, router]);
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="space-y-3 px-4 pt-4 sm:px-8">
        <div className="flex justify-between">
          <p className="text-sm text-neutral-700 dark:text-neutral-300">{label}</p>
          <button
            type="button"
            disabled={state.busy}
            onClick={() => setExitOpen(true)}
            className={`${button} underline`}
          >
            Exit
          </button>
        </div>
        <div
          role="progressbar"
          aria-label="Fragrance quiz progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          aria-valuetext={label}
          className="h-1.5 rounded-full bg-neutral-200 dark:bg-neutral-800"
        >
          <motion.div
            className="h-full rounded-full bg-neutral-800 dark:bg-neutral-100"
            initial={false}
            animate={{ width: `${percent}%` }}
            transition={transitions.step}
          />
        </div>
      </header>
      <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col justify-center overflow-x-hidden px-4 py-8 sm:px-8">
        <AnimatePresence mode="popLayout" custom={state.direction} initial={false}>
          <motion.section
            key={key}
            custom={state.direction}
            variants={variants.step}
            initial="enter"
            animate="center"
            exit="exit"
            transition={transitions.step}
            className="flex flex-col gap-5"
          >
            <div className="space-y-1 text-center">
              <h1 ref={heading} tabIndex={-1} className="text-2xl font-semibold outline-none">
                {result ? "Your scent preferences" : question.title}
              </h1>
              <p className="text-sm text-neutral-600 dark:text-neutral-400">
                {result
                  ? "Discover fragrances that align with the notes and experiences you enjoy."
                  : question.hint}
              </p>
            </div>
            {result && state.result ? (
              <FragranceResult
                result={state.result}
                definition={definition}
                busy={state.busy || state.phase === "saved"}
                onReview={controller.review}
                onConfirm={controller.confirm}
              />
            ) : question.id === "favourites" ? (
              <FavoriteSearch controller={controller} state={state} />
            ) : (
              <FragranceOptions controller={controller} state={state} question={question} />
            )}
          </motion.section>
        </AnimatePresence>
        {state.error && (
          <p role="alert" className="mt-5 text-center text-sm text-red-700 dark:text-red-400">
            {state.error}
          </p>
        )}
        {state.phase === "saved" && <p role="status">Fragrance profile saved</p>}
      </main>
      {!result && (
        <footer className="mx-auto flex w-full max-w-3xl justify-between px-4 pb-6 sm:px-8">
          <button
            type="button"
            disabled={state.index === 0 || state.busy}
            onClick={controller.back}
            className={`${button} border border-neutral-400`}
          >
            Back
          </button>
          <button
            type="button"
            disabled={!controller.canNext() || state.busy}
            onClick={controller.next}
            className={`${button} bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900`}
          >
            {state.busy ? "Working…" : controller.nextLabel()}
          </button>
        </footer>
      )}
      {exitOpen && (
        <Modal labelledBy={exitTitle} onClose={() => setExitOpen(false)}>
          <div className="space-y-3 p-5">
            <h2 id={exitTitle} className="font-semibold">
              Exit the fragrance quiz?
            </h2>
            <p className="text-sm">
              Your current quiz answers will be discarded. Your saved profile is retained.
            </p>
            <div className="flex justify-end gap-3">
              <button
                type="button"
                className={`${button} border border-neutral-400 dark:border-neutral-600`}
                onClick={() => setExitOpen(false)}
              >
                Cancel
              </button>
              <button
                type="button"
                className={`${button} bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900`}
                onClick={controller.exit}
              >
                Exit quiz
              </button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}

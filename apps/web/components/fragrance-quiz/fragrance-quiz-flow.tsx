"use client";
import { AnimatePresence, motion } from "motion/react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import type { FragranceDefinition } from "@/lib/fragrance-quiz";
import { transitions, variants } from "@/lib/motion";
import { useFragranceQuiz } from "@/lib/use-fragrance-quiz";
import { FavoriteSearch } from "./favorite-search";
import { FragranceOptions } from "./question-step";
import { FragranceResult } from "./result-reveal";
export function FragranceQuizFlow({ definition }: { definition: FragranceDefinition }) {
  const router = useRouter();
  const { state, controller } = useFragranceQuiz(definition);
  const [exitOpen, setExitOpen] = useState(false);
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
          <Button variant="quiet" size="sm" disabled={state.busy} onClick={() => setExitOpen(true)}>
            Exit
          </Button>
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
          <Button disabled={state.index === 0 || state.busy} onClick={controller.back}>
            Back
          </Button>
          <Button
            variant="primary"
            disabled={!controller.canNext() || state.busy}
            onClick={controller.next}
          >
            {state.busy ? "Working…" : controller.nextLabel()}
          </Button>
        </footer>
      )}
      {exitOpen && (
        <ConfirmDialog
          title="Exit the fragrance quiz?"
          detail={
            state.index > 0
              ? `You are on question ${state.index + 1} of ${definition.questions.length}.`
              : undefined
          }
          confirmLabel="Exit quiz"
          onCancel={() => setExitOpen(false)}
          onConfirm={controller.exit}
        >
          Your current quiz answers will be discarded. Your saved profile is retained.
        </ConfirmDialog>
      )}
    </div>
  );
}

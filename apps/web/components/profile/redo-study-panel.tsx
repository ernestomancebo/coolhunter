"use client";

import { useId, useState, type RefObject } from "react";
import { Modal } from "@/components/modal";
import { REDO_STEPS, redoStep } from "@/lib/redo-session";
import type { ColourView } from "@/lib/profile";
import type { ColourStudy } from "@/lib/use-colour-study";
import { Close } from "./icons";
import { SelfieDropzone } from "./selfie-dropzone";
import { StudyQuiz, type QuizValue } from "./study-quiz";
import { StudyResult } from "./study-result";

const EMPTY_QUIZ: QuizValue = { jewellery: null, tan: null };

/**
 * The dialog's frame and its three steps, over a study it does not own. `onClose` is every way out
 * (Close, Cancel, Keep my current season, Escape); only "Yes, that's me" writes anything.
 */
export function RedoStudyPanel({
  study,
  saved,
  onClose,
  returnFocus,
}: {
  study: ColourStudy;
  saved: ColourView | null;
  onClose(): void;
  returnFocus?: RefObject<HTMLElement | null>;
}) {
  const titleId = useId();
  const [quiz, setQuiz] = useState<QuizValue>(EMPTY_QUIZ);
  const { state } = study;
  const step = redoStep(state.kind);
  const retake = () => {
    setQuiz(EMPTY_QUIZ);
    study.retake();
  };
  return (
    <Modal labelledBy={titleId} onClose={onClose} returnFocus={returnFocus}>
      <div className="flex items-center border-b border-neutral-200 px-5 py-4 dark:border-neutral-800">
        <h2 id={titleId} className="text-base font-semibold">
          {saved ? "Redo colour study" : "Start colour study"}
        </h2>
        <button
          type="button"
          aria-label="Close"
          onClick={onClose}
          className="ml-auto rounded-lg p-1 hover:bg-neutral-100 dark:hover:bg-neutral-800"
        >
          <Close aria-hidden="true" className="size-4" />
        </button>
      </div>
      <ol className="flex gap-2 border-b border-neutral-100 px-5 py-2.5 text-xs dark:border-neutral-800">
        {REDO_STEPS.map(({ id, label }) => (
          <li
            key={id}
            aria-current={id === step ? "step" : undefined}
            className={`rounded-full px-3 py-0.5 ${id === step ? "bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900" : "bg-neutral-100 text-neutral-700 dark:bg-neutral-800 dark:text-neutral-300"}`}
          >
            {label}
          </li>
        ))}
      </ol>
      <div className="flex min-h-64 flex-col gap-3 px-5 py-4">
        <p className="text-sm text-neutral-700 dark:text-neutral-300">
          {saved
            ? `Your current season, ${saved.season}, stays until you confirm a new one.`
            : "Nothing is saved until you confirm."}
        </p>
        {state.kind === "questions" ? (
          <StudyQuiz
            value={quiz}
            onChange={setQuiz}
            onRetake={retake}
            onDone={() => quiz.jewellery && quiz.tan && void study.answer(quiz.jewellery, quiz.tan)}
          />
        ) : state.kind === "result" ? (
          <StudyResult
            season={state.season}
            palette={state.palette}
            neutrals={state.neutrals}
            onConfirm={() => void study.confirm()}
            onRetake={retake}
            onChangeAnswers={study.changeAnswers}
            onKeep={saved ? onClose : undefined}
          />
        ) : state.kind === "confirmed" ? (
          <p role="status" className="text-center text-sm text-neutral-700 dark:text-neutral-300">
            Saving your season...
          </p>
        ) : (
          <SelfieDropzone
            state={state}
            onFile={(file) => void study.chooseFile(file)}
            onRetake={retake}
            onUseThisRead={study.useThisRead}
          />
        )}
      </div>
      <div className="flex justify-end border-t border-neutral-200 px-5 py-3 dark:border-neutral-800">
        <button
          type="button"
          onClick={onClose}
          className="rounded-xl border border-neutral-600 px-4 py-2 text-sm"
        >
          Cancel
        </button>
      </div>
    </Modal>
  );
}

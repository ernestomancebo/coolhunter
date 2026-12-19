"use client";

import { useEffect, useRef, useState } from "react";
import { SelfieDropzone } from "@/components/profile/selfie-dropzone";
import { StudyQuiz, type QuizValue } from "@/components/profile/study-quiz";
import { StudyResult } from "@/components/profile/study-result";
import { StudyExit } from "@/lib/study-exit";
import { useColourStudy } from "@/lib/use-colour-study";
import type { ColourView } from "@/lib/profile";

/**
 * The colour study's three screens. The study starts empty each time the step opens, so a step
 * entered again never trusts screen state; a season the profile already holds is shown first.
 * Confirming with "Yes, that's me" tells the flow, which moves on at once.
 */
export function ColourStep({
  saved,
  onConfirmed,
  onKeep,
}: {
  saved: ColourView | null;
  /** Resolves true when the flow moved on because of this confirmation. */
  onConfirmed(): Promise<boolean>;
  onKeep(): void;
}) {
  const study = useColourStudy();
  const [quiz, setQuiz] = useState<QuizValue>({ jewellery: null, tan: null });
  const [redo, setRedo] = useState(false);
  const { state } = study;

  const [stayed, setStayed] = useState(false);
  const confirmed = useRef(onConfirmed);
  useEffect(() => {
    confirmed.current = onConfirmed;
  });
  useEffect(() => {
    if (state.kind !== "confirmed") return;
    let live = true;
    void confirmed.current().then((moved) => live && setStayed(!moved));
    return () => {
      live = false;
    };
  }, [state.kind]);

  // Leaving the step by any route (Next, Back, Skip, finishing) unmounts it: an open study must not
  // stay on the server, where the chat would read the next message as its answer.
  const kind = useRef(state.kind);
  const discard = useRef(study.discard);
  const confirming = useRef(false);
  useEffect(() => {
    kind.current = state.kind;
    discard.current = study.discard;
    if (state.kind !== "result") confirming.current = false;
  });
  const exit = useRef<StudyExit | null>(null);
  useEffect(() => {
    const session = (exit.current ??= new StudyExit(() => discard.current));
    return () => session.leave(kind.current, confirming.current);
    // the refs are read at unmount on purpose: they hold the latest screen, not the first
  }, []);

  const retake = () => {
    setRedo(true);
    setQuiz({ jewellery: null, tan: null });
    study.retake();
  };

  if (saved && !redo && state.kind === "idle") {
    return (
      <StudyResult
        season={saved.season}
        palette={saved.palette}
        neutrals={saved.neutrals}
        onConfirm={onKeep}
        onRetake={retake}
        onChangeAnswers={retake}
      />
    );
  }
  switch (state.kind) {
    case "questions":
      return (
        <StudyQuiz
          value={quiz}
          onChange={setQuiz}
          onRetake={retake}
          onDone={() => quiz.jewellery && quiz.tan && void study.answer(quiz.jewellery, quiz.tan)}
        />
      );
    case "result":
      return (
        <StudyResult
          season={state.season}
          palette={state.palette}
          neutrals={state.neutrals}
          onConfirm={() => {
            confirming.current = true;
            void study.confirm();
          }}
          onRetake={retake}
          onChangeAnswers={study.changeAnswers}
        />
      );
    case "confirmed":
      return (
        <p role="status" className="text-center text-sm text-neutral-700 dark:text-neutral-300">
          {stayed ? "Your season is saved. Press Next to continue." : "Saving your season..."}
        </p>
      );
    default:
      return (
        <SelfieDropzone
          state={state}
          onFile={(file) => void study.chooseFile(file)}
          onRetake={retake}
          onUseThisRead={study.useThisRead}
        />
      );
  }
}

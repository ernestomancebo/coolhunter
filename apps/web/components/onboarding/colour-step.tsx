"use client";

import { useEffect, useState } from "react";
import { SelfieDropzone } from "@/components/profile/selfie-dropzone";
import { StudyQuiz, type QuizValue } from "@/components/profile/study-quiz";
import { StudyResult } from "@/components/profile/study-result";
import { useColourStudy } from "@/lib/use-colour-study";
import type { ColourView } from "@/lib/profile";

/**
 * The colour study's three screens. The study starts empty each time the step opens, so a step
 * entered again never trusts screen state; a season the profile already holds is shown first.
 * Confirming with "Yes, that's me" tells the flow, which moves on at once.
 */
export function ColourStep({ saved, onConfirmed, onKeep }: {
  saved: ColourView | null;
  onConfirmed(): void;
  onKeep(): void;
}) {
  const study = useColourStudy();
  const [quiz, setQuiz] = useState<QuizValue>({ jewellery: null, tan: null });
  const [redo, setRedo] = useState(false);
  const { state } = study;

  useEffect(() => {
    if (state.kind === "confirmed") onConfirmed();
  }, [state.kind, onConfirmed]);

  const retake = () => {
    setRedo(true);
    setQuiz({ jewellery: null, tan: null });
    study.retake();
  };

  if (saved && !redo && state.kind === "idle") {
    return <StudyResult season={saved.season} palette={saved.palette} neutrals={saved.neutrals} onConfirm={onKeep} onRetake={retake} onChangeAnswers={retake} />;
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
          onConfirm={() => void study.confirm()}
          onRetake={retake}
          onChangeAnswers={study.changeAnswers}
        />
      );
    case "confirmed":
      return <p className="text-center text-sm text-neutral-700 dark:text-neutral-300">Saved. Moving on.</p>;
    default:
      return <SelfieDropzone state={state} onFile={(file) => void study.chooseFile(file)} onRetake={retake} onUseThisRead={study.useThisRead} />;
  }
}

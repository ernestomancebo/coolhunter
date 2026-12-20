"use client";

import { useEffect, useMemo, useRef, useSyncExternalStore } from "react";
import { StyleQuizController, type QuizState } from "./style-quiz-controller";
import { styleQuizApi, type QuizDefinition } from "./style-quiz";

/** A thin React wrapper over StyleQuizController. */
export function useStyleQuiz(definition: QuizDefinition): {
  state: QuizState;
  controller: StyleQuizController;
} {
  const controller = useMemo(
    () =>
      new StyleQuizController(definition, {
        preview: (answers) => styleQuizApi.preview(answers),
        confirm: (answers) => styleQuizApi.confirm(answers),
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the quiz runs on the definition the page loaded, once
    [],
  );
  // dispose is final, and StrictMode runs an effect's cleanup and then its body again on the same
  // controller: dispose only once the cleanup was not followed by a remount.
  const pending = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    if (pending.current !== null) clearTimeout(pending.current);
    pending.current = null;
    return () => {
      pending.current = setTimeout(controller.dispose, 0);
    };
  }, [controller]);
  const state = useSyncExternalStore(
    controller.subscribe,
    () => controller.state,
    () => controller.state,
  );
  return { state, controller };
}

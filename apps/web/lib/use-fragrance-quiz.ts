"use client";
import { useEffect, useMemo, useRef, useSyncExternalStore } from "react";
import { FragranceQuizController } from "./fragrance-quiz-controller";
import { fragranceQuizApi, type FragranceDefinition } from "./fragrance-quiz";
export function useFragranceQuiz(definition: FragranceDefinition) {
  const controller = useMemo(
    () => new FragranceQuizController(definition, fragranceQuizApi),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the loaded definition is fixed for the session
    [],
  );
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
  return { controller, state };
}

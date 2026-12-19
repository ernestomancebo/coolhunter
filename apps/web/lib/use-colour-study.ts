"use client";

import { useAuth } from "@clerk/nextjs";
import { uploadPresigned } from "@vercel/blob/client";
import { useMemo, useSyncExternalStore } from "react";
import { StudyController, type StudyDeps } from "./study-controller";
import type { Jewellery, StudyUi, Tan } from "./study-flow";

export type ColourStudy = {
  state: StudyUi;
  chooseFile(file: File): Promise<void>;
  useThisRead(): void;
  answer(jewellery: Jewellery, tan: Tan): Promise<void>;
  confirm(): Promise<void>;
  retake(): void;
  changeAnswers(): void;
  discard(): Promise<void>;
};

/** A thin React wrapper over StudyController; `deps` replaces Clerk's user and the Blob upload. */
export function useColourStudy(deps?: Partial<StudyDeps>): ColourStudy {
  const { userId } = useAuth();
  const controller = useMemo(
    () => new StudyController({ userId: () => userId, upload: uploadPresigned, ...deps }),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- deps is a stable injection point, not live state
    [userId],
  );
  const state = useSyncExternalStore(
    controller.subscribe,
    () => controller.state,
    () => controller.state,
  );
  return {
    state,
    chooseFile: controller.chooseFile,
    useThisRead: controller.useThisRead,
    answer: controller.answer,
    confirm: controller.confirm,
    retake: controller.retake,
    changeAnswers: controller.changeAnswers,
    discard: controller.discard,
  };
}

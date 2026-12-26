"use client";

import { uploadPresigned } from "@vercel/blob/client";
import { useEffect, useMemo, useRef, useSyncExternalStore } from "react";
import { AddClothesController, type WizardState } from "./add-clothes-controller";
import { closetApi, type ClosetView } from "./closet";

/** A thin React wrapper over AddClothesController, on the closet the page loaded. */
export function useAddClothes(
  initial: ClosetView,
  again = false,
): {
  state: WizardState;
  controller: AddClothesController;
} {
  const controller = useMemo(
    () => new AddClothesController(initial, { api: closetApi, upload: uploadPresigned }, { again }),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the wizard starts from the closet the page loaded, once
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

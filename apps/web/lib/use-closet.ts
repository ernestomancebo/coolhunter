"use client";

import { uploadPresigned } from "@vercel/blob/client";
import { useEffect, useMemo, useRef, useSyncExternalStore } from "react";
import { closetApi, type ClosetView } from "./closet";
import { ClosetController, type ClosetState } from "./closet-controller";

/** A thin React wrapper over ClosetController, on the closet the page loaded. */
export function useCloset(initial: ClosetView): {
  state: ClosetState;
  controller: ClosetController;
} {
  const controller = useMemo(
    () => new ClosetController(initial, { api: closetApi, upload: uploadPresigned }),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- starts from the closet the page loaded, once
    [],
  );
  // dispose is final, and StrictMode runs an effect's cleanup and then its body again: dispose only
  // once the cleanup was not followed by a remount.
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

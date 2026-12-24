"use client";

import { AnimatePresence } from "motion/react";
import { useEffect, useRef, useState } from "react";
import type { ColourView } from "@/lib/profile";
import { buttonClass } from "@/components/ui/button";
import { RedoSession } from "@/lib/redo-session";
import { useColourStudy } from "@/lib/use-colour-study";
import { RedoStudyPanel } from "./redo-study-panel";

/** Runs one open dialog: its own colour study, and a session that closes it and refreshes the page once. */
function RedoStudyDialog({
  saved,
  refresh,
  onClose,
  returnFocus,
}: {
  saved: ColourView | null;
  refresh(): Promise<void>;
  onClose(): void;
  returnFocus: React.RefObject<HTMLElement | null>;
}) {
  const study = useColourStudy();
  const deps = {
    discard: () => study.discard(),
    refresh,
    close: onClose,
  };
  const [session] = useState(() => new RedoSession(deps));
  useEffect(() => session.update(deps));
  const kind = study.state.kind;
  useEffect(() => {
    if (kind === "confirmed") void session.confirmed();
    else if (kind !== "result") session.confirmFailed();
  }, [kind, session]);
  // Sending the confirm is recorded first, so a close that follows waits for it instead of discarding.
  const guarded = {
    ...study,
    confirm: () => {
      session.requestConfirm();
      return study.confirm();
    },
  };
  return (
    <RedoStudyPanel
      study={guarded}
      saved={saved}
      returnFocus={returnFocus}
      onClose={() => session.close(study.state.kind)}
    />
  );
}

/** The colour row's button and the dialog it opens. */
export function RedoStudyAction({
  saved,
  refresh,
}: {
  saved: ColourView | null;
  refresh(): Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  return (
    <>
      <button
        ref={trigger}
        type="button"
        onClick={() => setOpen(true)}
        className={
          saved
            ? "rounded-xl border border-neutral-700 px-4 py-2 text-sm font-medium text-neutral-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 dark:border-neutral-300 dark:text-neutral-100 dark:focus-visible:outline-neutral-100"
            : buttonClass("primary")
        }
      >
        {saved ? "Redo colour study" : "Start colour study"}
      </button>
      <AnimatePresence>
        {open && (
          <RedoStudyDialog
            saved={saved}
            refresh={refresh}
            returnFocus={trigger}
            onClose={() => {
              trigger.current?.focus();
              setOpen(false);
            }}
          />
        )}
      </AnimatePresence>
    </>
  );
}

"use client";

import Link from "next/link";
import { AnimatePresence } from "motion/react";
import { useEffect, useRef, useState, type RefObject } from "react";
import { buttonClass } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { styleQuizApi } from "@/lib/style-quiz";

/** Confirms clearing the style; only Clear deletes, then the page refreshes. A failure stays in the dialog. */
function ClearStyleDialog({
  refresh,
  onClose,
  onCleared,
  returnFocus,
}: {
  refresh(): Promise<void>;
  onClose(): void;
  /** Called once the style is gone, before the dialog closes. */
  onCleared(): void;
  returnFocus: RefObject<HTMLElement | null>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const close = () => {
    if (!busy) onClose();
  };
  const clear = async () => {
    setBusy(true);
    setError(null);
    try {
      await styleQuizApi.clear();
    } catch {
      setError("We couldn't clear your style. Try again.");
      setBusy(false);
      return;
    }
    try {
      await refresh();
    } finally {
      onCleared();
      onClose();
    }
  };
  return (
    <ConfirmDialog
      tone="danger"
      title="Clear your style?"
      confirmLabel={busy ? "Clearing..." : "Clear"}
      cancelLabel="Keep my style"
      busy={busy}
      returnFocus={returnFocus}
      onCancel={close}
      onConfirm={() => void clear()}
    >
      <p>This deletes your quiz answers and results. You can retake the quiz any time.</p>
      {error && (
        <p role="alert" className="mt-2 text-danger">
          {error}
        </p>
      )}
    </ConfirmDialog>
  );
}

/** The My Style row's actions: take or retake the quiz, and (with a result) clear it. */
export function StyleRowActions({
  hasResult,
  refresh,
}: {
  hasResult: boolean;
  refresh(): Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const takeQuiz = useRef<HTMLAnchorElement>(null);
  // Clear unmounts its own trigger, so a cleared style sends focus to the quiz link instead.
  const [cleared, setCleared] = useState(false);
  useEffect(() => {
    if (cleared && !open) takeQuiz.current?.focus({ preventScroll: true });
  }, [cleared, open]);
  return (
    <div className="flex flex-wrap gap-3">
      <Link
        ref={takeQuiz}
        href="/profile/style-quiz"
        className={buttonClass(hasResult ? "secondary" : "primary")}
      >
        {hasResult ? "Retake the quiz" : "Take the quiz"}
      </Link>
      {hasResult && (
        <>
          <button
            ref={trigger}
            type="button"
            onClick={() => setOpen(true)}
            className={buttonClass("secondary")}
          >
            Clear my style
          </button>
          <AnimatePresence>
            {open && (
              <ClearStyleDialog
                refresh={refresh}
                returnFocus={trigger}
                onCleared={() => setCleared(true)}
                onClose={() => setOpen(false)}
              />
            )}
          </AnimatePresence>
        </>
      )}
    </div>
  );
}

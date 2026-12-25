"use client";

import Link from "next/link";
import { AnimatePresence } from "motion/react";
import { useEffect, useRef, useState, type RefObject } from "react";
import { buttonClass } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { clearFragrance } from "@/lib/scents";

/** Confirms clearing fragrance preferences; only Clear deletes, then the page refreshes. A failure stays in the dialog. */
function ClearFragranceDialog({
  refresh,
  onClose,
  onCleared,
  returnFocus,
}: {
  refresh(): Promise<void>;
  onClose(): void;
  /** Called once the fragrance profile is gone, before the dialog closes. */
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
      await clearFragrance();
    } catch {
      setError("We couldn't clear your fragrance profile. Try again.");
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
      title="Clear your fragrance profile?"
      confirmLabel={busy ? "Clearing..." : "Clear"}
      cancelLabel="Keep my profile"
      busy={busy}
      returnFocus={returnFocus}
      onCancel={close}
      onConfirm={() => void clear()}
    >
      <p>
        This clears your saved fragrance preferences and the scents you have told the shopper about.
        You can retake the quiz any time.
      </p>
      {error && (
        <p role="alert" className="mt-2 text-danger">
          {error}
        </p>
      )}
    </ConfirmDialog>
  );
}

/** The My Fragrance row's actions: take or retake the quiz, and (with a result) clear it. */
export function FragranceRowActions({
  hasResult,
  hasQuiz = hasResult,
  refresh,
}: {
  /** Anything to clear: a quiz result or stated scents. */
  hasResult: boolean;
  /** A quiz result exists; the link says retake. */
  hasQuiz?: boolean;
  refresh(): Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const takeQuiz = useRef<HTMLAnchorElement>(null);
  // Clear unmounts its own trigger, so a cleared fragrance profile sends focus to the quiz link instead.
  const [cleared, setCleared] = useState(false);
  useEffect(() => {
    if (cleared && !open) takeQuiz.current?.focus({ preventScroll: true });
  }, [cleared, open]);
  return (
    <div className="flex flex-wrap gap-3">
      <Link
        ref={takeQuiz}
        href="/profile/fragrance-quiz"
        className={buttonClass(hasQuiz ? "secondary" : "primary")}
      >
        {hasQuiz ? "Retake the quiz" : "Take the fragrance quiz"}
      </Link>
      {hasResult && (
        <>
          <button
            ref={trigger}
            type="button"
            onClick={() => setOpen(true)}
            className={buttonClass("secondary")}
          >
            Clear my fragrance
          </button>
          <AnimatePresence>
            {open && (
              <ClearFragranceDialog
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

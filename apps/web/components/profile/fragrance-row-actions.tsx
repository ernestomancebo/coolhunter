"use client";

import Link from "next/link";
import { AnimatePresence } from "motion/react";
import { useEffect, useId, useRef, useState, type RefObject } from "react";
import { Modal } from "@/components/modal";
import { buttonClass } from "@/components/ui/button";
import { clearFragrance } from "@/lib/scents";

const BUTTON =
  "rounded-xl border border-neutral-700 px-4 py-2 text-sm font-medium text-neutral-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 dark:border-neutral-300 dark:text-neutral-100 dark:focus-visible:outline-neutral-100";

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
  const titleId = useId();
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
    <Modal labelledBy={titleId} onClose={close} returnFocus={returnFocus}>
      <div className="flex flex-col gap-2 px-5 py-4">
        <h2 id={titleId} className="text-base font-semibold">
          Clear your fragrance profile?
        </h2>
        <p className="text-sm">
          This clears your saved fragrance preferences and the scents you have told the shopper
          about. You can retake the quiz any time.
        </p>
        {error && (
          <p role="alert" className="text-sm text-red-800 dark:text-red-300">
            {error}
          </p>
        )}
      </div>
      <div className="flex justify-end gap-3 border-t border-neutral-200 px-5 py-3 dark:border-neutral-800">
        <button
          type="button"
          disabled={busy}
          onClick={close}
          className="rounded-xl border border-neutral-600 px-4 py-2 text-sm disabled:opacity-40"
        >
          Cancel
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void clear()}
          className="rounded-xl bg-red-800 px-4 py-2 text-sm font-medium text-white disabled:opacity-40"
        >
          {busy ? "Clearing..." : "Clear"}
        </button>
      </div>
    </Modal>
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
        className={hasQuiz ? BUTTON : buttonClass("primary")}
      >
        {hasQuiz ? "Retake the quiz" : "Take the fragrance quiz"}
      </Link>
      {hasResult && (
        <>
          <button ref={trigger} type="button" onClick={() => setOpen(true)} className={BUTTON}>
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

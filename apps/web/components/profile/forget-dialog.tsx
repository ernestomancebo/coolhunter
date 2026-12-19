"use client";

import { useEffect, useId, useState, useSyncExternalStore, type RefObject } from "react";
import { Modal } from "@/components/modal";
import { canForget, ForgetAction, FORGET_PHRASE } from "@/lib/forget";
import { deleteProfile } from "@/lib/profile";
import { Close } from "./icons";

const DELETED = [
  "Your gender, sizes, colour season and palette, country and currency",
  "All your conversations with the shopper",
  "When you joined and that you finished the setup, so the setup starts again",
];

/**
 * The confirmation for Forget my profile. The red button works only once "forget me" is typed;
 * `onForget` runs once after the delete worked (the page then leaves), and a failure stays here.
 */
export function ForgetDialog({
  onForget,
  onClose,
  returnFocus,
  forget,
}: {
  onForget(): void;
  onClose(): void;
  returnFocus?: RefObject<HTMLElement | null>;
  /** Replaces the DELETE /api/profile call. */
  forget?: () => Promise<void>;
}) {
  const titleId = useId();
  const inputId = useId();
  const [text, setText] = useState("");
  // One action for the dialog's life; it calls the latest props.
  const [action] = useState(() => new ForgetAction(forget ?? (() => deleteProfile()), onForget));
  useEffect(() => action.update(forget ?? (() => deleteProfile()), onForget));
  const { phase, error } = useSyncExternalStore(
    action.subscribe,
    () => action.state,
    () => action.state,
  );
  const busy = phase !== "idle";
  const close = () => {
    if (action.canClose()) onClose();
  };
  return (
    <Modal labelledBy={titleId} onClose={close} returnFocus={returnFocus}>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void action.submit(text);
        }}
      >
        <div className="flex items-center border-b border-neutral-200 px-5 py-4 dark:border-neutral-800">
          <h2 id={titleId} className="text-base font-semibold">
            Forget my profile
          </h2>
          <button
            type="button"
            aria-label="Close"
            disabled={busy}
            onClick={close}
            className="ml-auto rounded-lg p-1 hover:bg-neutral-100 disabled:opacity-40 dark:hover:bg-neutral-800"
          >
            <Close aria-hidden="true" className="size-4" />
          </button>
        </div>
        <div className="flex flex-col gap-4 px-5 py-4 text-sm">
          <p>This deletes everything the shopper keeps about you:</p>
          <ul className="list-disc pl-5">
            {DELETED.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
          <p className="font-semibold text-red-800 dark:text-red-300">This cannot be undone.</p>
          <label htmlFor={inputId} className="flex flex-col gap-1">
            <span>
              Type <b>{FORGET_PHRASE}</b> to confirm
            </span>
            <input
              id={inputId}
              value={text}
              onChange={(event) => setText(event.target.value)}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              disabled={busy}
              className="rounded-lg border border-neutral-400 bg-white px-3 py-2 text-neutral-900 dark:border-neutral-600 dark:bg-neutral-950 dark:text-neutral-100"
            />
          </label>
          {error && (
            <p role="alert" className="text-red-800 dark:text-red-300">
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
            type="submit"
            disabled={busy || !canForget(text)}
            className="rounded-xl bg-red-800 px-4 py-2 text-sm font-medium text-white disabled:opacity-40"
          >
            {phase === "idle" ? "Forget my profile" : "Forgetting..."}
          </button>
        </div>
      </form>
    </Modal>
  );
}

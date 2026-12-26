"use client";

import { useEffect, useId, useState, useSyncExternalStore, type RefObject } from "react";
import { Modal } from "@/components/modal";
import { Button } from "@/components/ui/button";
import { ConfirmSign } from "@/components/ui/confirm-dialog";
import { canForget, ForgetAction, FORGET_PHRASE } from "@/lib/forget";
import { deleteProfile } from "@/lib/profile";

const DELETED = [
  "Your gender, sizes, colour season and palette, country and currency",
  "All your conversations with the shopper",
  "Your closet, if you use it: every garment, its pictures and any photo still waiting",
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
        <div className="flex flex-col items-center gap-3 px-6 pt-6 text-center">
          <ConfirmSign tone="danger" />
          <h2 id={titleId} className="text-xl font-semibold">
            Forget my profile
          </h2>
        </div>
        <div className="flex flex-col gap-4 px-6 py-4 text-sm">
          <p>This deletes everything the shopper keeps about you:</p>
          <ul className="list-disc pl-5">
            {DELETED.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
          <p className="font-semibold text-danger">This cannot be undone.</p>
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
              className="min-h-11 rounded-tile border border-line-strong bg-surface px-3 py-2 text-fg"
            />
          </label>
          {error && (
            <p role="alert" className="text-danger">
              {error}
            </p>
          )}
        </div>
        <div className="flex flex-col-reverse gap-3 px-6 pb-6 sm:flex-row sm:justify-center">
          <Button disabled={busy} onClick={close}>
            Keep my profile
          </Button>
          <Button type="submit" variant="danger" disabled={busy || !canForget(text)}>
            {phase === "idle" ? "Forget my profile" : "Forgetting..."}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

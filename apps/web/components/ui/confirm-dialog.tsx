"use client";

import { type ReactNode, type RefObject, useId } from "react";
import { Modal } from "@/components/modal";
import { Button } from "./button";

export type ConfirmTone = "warning" | "danger" | "neutral";

const badge: Record<ConfirmTone, { box: string; glyph: ReactNode }> = {
  warning: {
    box: "bg-warning-soft text-warning",
    glyph: (
      <path d="M12 3 2.5 20h19L12 3Zm0 6v5m0 3v.01" strokeLinecap="round" strokeLinejoin="round" />
    ),
  },
  danger: {
    box: "bg-danger-soft text-danger",
    glyph: (
      <path
        d="M4 7h16M9 7V4h6v3m-8 0 1 13h8l1-13M10 11v5m4-5v5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    ),
  },
  neutral: {
    box: "bg-raised text-fg",
    glyph: <path d="M12 8v5m0 3v.01M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z" strokeLinecap="round" />,
  },
};

const confirmVariant = { warning: "warning", danger: "danger", neutral: "primary" } as const;

/** The round sign at the top of a confirm: amber for lost progress, red for permanent. */
export function ConfirmSign({ tone }: { tone: ConfirmTone }) {
  const { box, glyph } = badge[tone];
  return (
    <span
      aria-hidden="true"
      className={`flex size-12 items-center justify-center rounded-full ${box}`}
    >
      <svg
        viewBox="0 0 24 24"
        className="size-6"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.75"
      >
        {glyph}
      </svg>
    </span>
  );
}

/**
 * The one way to ask "are you sure?" before leaving, skipping or discarding something.
 * The safe choice ("keep going") comes first, so it has focus and answers Escape; the
 * consequence button sits on the right in the tone of what would be lost.
 */
export function ConfirmDialog({
  tone = "warning",
  title,
  children,
  detail,
  confirmLabel,
  cancelLabel = "Keep going",
  busy = false,
  returnFocus,
  onConfirm,
  onCancel,
}: {
  tone?: ConfirmTone;
  title: string;
  /** What is lost and what is kept. */
  children?: ReactNode;
  /** How much is at stake, e.g. "You are on question 5 of 8." */
  detail?: string;
  confirmLabel: string;
  cancelLabel?: string;
  busy?: boolean;
  /** Where focus goes back to; else whatever had it when the dialog opened. */
  returnFocus?: RefObject<HTMLElement | null>;
  onConfirm(): void;
  onCancel(): void;
}) {
  const titleId = useId();
  return (
    <Modal labelledBy={titleId} onClose={onCancel} returnFocus={returnFocus}>
      <div className="flex flex-col items-center gap-4 p-6 text-center">
        <ConfirmSign tone={tone} />
        <h2 id={titleId} className="text-xl font-semibold">
          {title}
        </h2>
        <div className="max-w-sm space-y-2 text-sm text-muted">
          {detail && <p className="font-medium text-fg">{detail}</p>}
          <div>{children}</div>
        </div>
        <div className="mt-2 flex w-full flex-col-reverse gap-3 sm:flex-row sm:justify-center">
          <Button variant="secondary" onClick={onCancel} disabled={busy}>
            {cancelLabel}
          </Button>
          <Button variant={confirmVariant[tone]} onClick={onConfirm} disabled={busy}>
            {confirmLabel}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

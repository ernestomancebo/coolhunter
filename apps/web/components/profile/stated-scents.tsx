"use client";

import { useId, useRef, useState } from "react";
import { scentClassLabel } from "@/lib/profile-summary";
import {
  removeScent,
  scentsApi,
  type ScentKind,
  type ScentNote,
  type ScentsView,
} from "@/lib/scents";

const GROUPS: { kind: ScentKind; label: string }[] = [
  { kind: "liked", label: "Scents you like" },
  { kind: "avoided", label: "Scents you avoid" },
];

function ScentGroup({
  kind,
  label,
  notes,
  busy,
  onRemove,
}: {
  kind: ScentKind;
  label: string;
  notes: ScentNote[];
  busy: boolean;
  onRemove(kind: ScentKind, note: string): void;
}) {
  const labelId = useId();
  if (notes.length === 0) return null;
  return (
    <div className="flex flex-col gap-1.5">
      <h3
        id={labelId}
        className="text-xs font-semibold tracking-wide text-neutral-600 uppercase dark:text-neutral-400"
      >
        {label}
      </h3>
      <ul aria-labelledby={labelId} className="flex flex-wrap gap-2">
        {notes.map((n) => {
          // A guessed or missing class is not shown: only a class the quiz's own table found.
          const cls = n.guessed ? null : scentClassLabel(n.scent_class);
          return (
            <li
              key={n.note}
              className="flex items-center gap-1 rounded-full border border-neutral-400 py-0.5 pr-0.5 pl-2.5 text-xs text-neutral-800 dark:border-neutral-500 dark:text-neutral-200"
            >
              <span>{n.note}</span>
              {cls && cls.toLowerCase() !== n.note.toLowerCase() && (
                <span className="text-neutral-600 dark:text-neutral-400">· {cls}</span>
              )}
              <button
                type="button"
                data-remove-scent=""
                aria-label={`Remove ${n.note}`}
                disabled={busy}
                onClick={() => onRemove(kind, n.note)}
                className="flex min-h-6 min-w-6 items-center justify-center rounded-full text-neutral-700 hover:bg-neutral-200 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-neutral-900 disabled:opacity-40 dark:text-neutral-300 dark:hover:bg-neutral-800 dark:focus-visible:outline-neutral-100"
              >
                <span aria-hidden="true">×</span>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/**
 * The scents the shopper stated in the chat, each removable. Adding is by chat only. After a removal
 * focus moves to the next tag's remove button, or the row heading when none is left.
 */
export function StatedScents({
  scents,
  refresh,
}: {
  scents: ScentsView;
  refresh(): Promise<void>;
}) {
  const root = useRef<HTMLDivElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const remove = async (kind: ScentKind, note: string) => {
    const all = [...scents.liked, ...scents.avoided];
    const index = all.findIndex(
      (n) => n.note === note && (kind === "liked") === scents.liked.includes(n),
    );
    // The last tag takes this component with it, so the row heading is found before the write.
    const heading = root.current
      ?.closest("section")
      ?.querySelector<HTMLElement>("[data-row-toggle]");
    const container = root.current;
    setBusy(true);
    setError(null);
    const outcome = await removeScent(scents, kind, note, {
      replace: (liked, avoided) => scentsApi.replace(liked, avoided),
      refresh,
    });
    setBusy(false);
    if (outcome === "failed") {
      setError("We couldn't remove that scent. Try again.");
      return;
    }
    // Once the refreshed row has rendered: the tag now at the removed one's place, else the heading.
    requestAnimationFrame(() => {
      const buttons = container?.isConnected
        ? container.querySelectorAll<HTMLElement>("[data-remove-scent]")
        : [];
      (buttons.length > 0 ? buttons[Math.min(index, buttons.length - 1)] : heading)?.focus({
        preventScroll: true,
      });
    });
  };
  return (
    <div ref={root} className="flex flex-col gap-4">
      {GROUPS.map(({ kind, label }) => (
        <ScentGroup
          key={kind}
          kind={kind}
          label={label}
          notes={scents[kind]}
          busy={busy}
          onRemove={(k, note) => void remove(k, note)}
        />
      ))}
      {error && (
        <p role="alert" className="text-sm text-red-800 dark:text-red-300">
          {error}
        </p>
      )}
    </div>
  );
}

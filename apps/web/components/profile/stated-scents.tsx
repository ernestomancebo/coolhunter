"use client";

import { AnimatePresence, motion } from "motion/react";
import { useId, useRef, useState } from "react";
import { transitions } from "@/lib/motion";
import { Close } from "./icons";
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
      <h3 id={labelId} className="text-xs font-semibold tracking-wide text-muted uppercase">
        {label}
      </h3>
      <ul aria-labelledby={labelId} className="flex flex-wrap gap-2">
        <AnimatePresence initial={false}>
          {notes.map((n) => {
            // A guessed or missing class is not shown: only a class the quiz's own table found.
            const cls = n.guessed ? null : scentClassLabel(n.scent_class);
            return (
              <motion.li
                key={n.note}
                layout
                initial={{ opacity: 0, scale: 0.9 }}
                animate={{ opacity: 1, scale: 1 }}
                exit={{ opacity: 0, scale: 0.9 }}
                transition={transitions.step}
                className="flex items-center gap-1 rounded-full border border-line-strong py-0.5 pr-0.5 pl-2.5 text-xs text-fg"
              >
                <span>{n.note}</span>
                {cls && cls.toLowerCase() !== n.note.toLowerCase() && (
                  <span className="text-muted">· {cls}</span>
                )}
                <button
                  type="button"
                  data-remove-scent=""
                  aria-label={`Remove ${n.note}`}
                  disabled={busy}
                  onClick={() => onRemove(kind, n.note)}
                  className="-my-1 flex size-9 items-center justify-center rounded-full text-muted hover:bg-raised hover:text-fg focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-fg disabled:opacity-40"
                >
                  <Close aria-hidden="true" className="size-3" />
                </button>
              </motion.li>
            );
          })}
        </AnimatePresence>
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
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  );
}

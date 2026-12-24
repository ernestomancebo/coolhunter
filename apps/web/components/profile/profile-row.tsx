"use client";

import { AnimatePresence, motion } from "motion/react";
import { useId, useState, type ComponentType, type ReactNode } from "react";
import { transitions } from "@/lib/motion";
import { AttentionDot } from "@/components/ui/attention-dot";
import { CaretDown } from "./icons";

/**
 * One row of the grouped list: an icon, a title, a one-line summary on the right and a chevron.
 * Rows start open and collapse with the chevron. An empty row says None and carries an Add tag.
 */
export function ProfileRow({
  title,
  Icon,
  summary,
  empty,
  anchor,
  todo,
  children,
}: {
  title: string;
  Icon: ComponentType<{ className?: string }>;
  /** The right-hand summary; ignored while `empty`. */
  summary: ReactNode;
  empty: boolean;
  /** The row's id, so the progress strip can link to it. */
  anchor?: string;
  /** A quiz or study still waiting: a pulsing dot by the title, and (while the row is empty) this hook instead of "None / Add". */
  todo?: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(true);
  const bodyId = useId();
  return (
    <section id={anchor} className="scroll-mt-4 border-t border-line first:border-t-0">
      <h2>
        <button
          type="button"
          data-row-toggle=""
          aria-expanded={open}
          aria-controls={bodyId}
          onClick={() => setOpen(!open)}
          className="flex w-full items-center min-h-14 gap-4 px-4 py-4 text-left hover:bg-raised focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-fg"
        >
          <span
            aria-hidden="true"
            className="flex size-8 shrink-0 items-center justify-center rounded-tile bg-raised text-fg"
          >
            <Icon className="size-5" />
          </span>
          <span className="flex items-center gap-2 text-base font-semibold text-fg">
            {title}
            {todo && <AttentionDot data-todo-dot="" />}
          </span>
          <span className="ml-auto flex min-w-0 items-center gap-2 text-sm text-muted">
            {empty && todo ? (
              <span data-todo-hook="" className="text-warning">
                {todo}
              </span>
            ) : empty ? (
              <>
                <span className="italic">None</span>
                <span
                  data-add-tag=""
                  onClick={(event) => {
                    event.stopPropagation();
                    setOpen(true);
                  }}
                  className="rounded-full border border-line-strong px-2 py-1 text-xs text-fg"
                >
                  Add
                </span>
              </>
            ) : (
              summary
            )}
            <CaretDown
              aria-hidden="true"
              className={`size-4 shrink-0 text-muted transition-transform ${open ? "rotate-180" : ""}`}
            />
          </span>
        </button>
      </h2>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            id={bodyId}
            key="body"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={transitions.row}
            className="overflow-hidden"
          >
            <div className="border-t border-dashed border-line py-4 pr-4 pl-16">{children}</div>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}

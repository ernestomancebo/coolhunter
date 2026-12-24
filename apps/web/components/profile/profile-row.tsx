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
    <section
      id={anchor}
      className="scroll-mt-4 border-t border-neutral-200 first:border-t-0 dark:border-neutral-800"
    >
      <h2>
        <button
          type="button"
          data-row-toggle=""
          aria-expanded={open}
          aria-controls={bodyId}
          onClick={() => setOpen(!open)}
          className="flex w-full items-center gap-4 px-4 py-3.5 text-left hover:bg-neutral-50 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-neutral-900 dark:hover:bg-neutral-900 dark:focus-visible:outline-neutral-100"
        >
          <span
            aria-hidden="true"
            className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-neutral-200 text-neutral-800 dark:bg-neutral-800 dark:text-neutral-100"
          >
            <Icon className="size-6" />
          </span>
          <span className="flex items-center gap-2 font-semibold text-neutral-900 dark:text-neutral-100">
            {title}
            {todo && <AttentionDot data-todo-dot="" />}
          </span>
          <span className="ml-auto flex min-w-0 items-center gap-2 text-sm text-neutral-700 dark:text-neutral-300">
            {empty && todo ? (
              <span data-todo-hook="" className="text-warning">
                {todo}
              </span>
            ) : empty ? (
              <>
                <span className="text-neutral-500 italic">None</span>
                <span
                  data-add-tag=""
                  onClick={(event) => {
                    event.stopPropagation();
                    setOpen(true);
                  }}
                  className="rounded-full border border-neutral-400 px-2 py-0.5 text-xs text-neutral-700 dark:border-neutral-500 dark:text-neutral-300"
                >
                  Add
                </span>
              </>
            ) : (
              summary
            )}
            <CaretDown
              aria-hidden="true"
              className={`size-4 shrink-0 text-neutral-500 transition-transform ${open ? "rotate-180" : ""}`}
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
            <div className="border-t border-dashed border-neutral-200 px-4 py-4 sm:pl-20 dark:border-neutral-800">
              {children}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}

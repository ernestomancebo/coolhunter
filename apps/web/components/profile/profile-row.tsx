"use client";

import { AnimatePresence, motion } from "motion/react";
import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentType,
  type ReactNode,
} from "react";
import { transitions } from "@/lib/motion";
import { AttentionDot } from "@/components/ui/attention-dot";
import { CaretDown } from "./icons";

/**
 * The open row's body. It opens and closes by height, and keeps animating when its content changes
 * height (a result replacing "None", a picker growing), which a plain `height: auto` would snap.
 */
function RowBody({ id, children }: { id: string; children: ReactNode }) {
  const inner = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState<number | null>(null);
  // After it has opened, follow the content closely: a child growing (a list opening) would otherwise
  // be clipped by a body still catching up.
  const [settled, setSettled] = useState(false);
  useLayoutEffect(() => {
    const el = inner.current;
    if (!el) return;
    const measure = () => setHeight(el.offsetHeight);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return (
    <motion.div
      id={id}
      key="body"
      initial={{ height: 0, opacity: 0 }}
      animate={{ height: height ?? "auto", opacity: 1 }}
      exit={{ height: 0, opacity: 0 }}
      transition={settled ? { duration: 0.1, ease: "easeOut" } : transitions.row}
      onAnimationComplete={() => setSettled(true)}
      className="overflow-hidden"
    >
      <div ref={inner} className="border-t border-dashed border-line py-4 pr-4 pl-16">
        {children}
      </div>
    </motion.div>
  );
}

/**
 * One row of the grouped list: an icon, a title, a one-line summary on the right and a chevron.
 * Rows start open and collapse with the chevron. An empty row says None and carries an Add tag.
 */
export function ProfileRow({
  title,
  Icon,
  summary,
  summaryKey,
  empty,
  anchor,
  todo,
  children,
}: {
  title: string;
  Icon: ComponentType<{ className?: string }>;
  /** The right-hand summary; ignored while `empty`. */
  summary: ReactNode;
  /** What the summary says, as a string: when it changes the summary fades to the new one. */
  summaryKey?: string;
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
            <AnimatePresence mode="wait" initial={false}>
              <motion.span
                key={empty ? "empty" : (summaryKey ?? "summary")}
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={transitions.step}
                className="flex min-w-0 items-center gap-2"
              >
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
              </motion.span>
            </AnimatePresence>
            <CaretDown
              aria-hidden="true"
              className={`size-4 shrink-0 text-muted transition-transform ${open ? "rotate-180" : ""}`}
            />
          </span>
        </button>
      </h2>
      <AnimatePresence initial={false}>
        {open && <RowBody id={bodyId}>{children}</RowBody>}
      </AnimatePresence>
    </section>
  );
}

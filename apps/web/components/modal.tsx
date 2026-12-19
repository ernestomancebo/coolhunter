"use client";

import { motion } from "motion/react";
import { useEffect, useRef, type ReactNode, type RefObject } from "react";
import { wrapFocus } from "@/lib/focus-trap";
import { transitions } from "@/lib/motion";

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * A modal dialog: Tab stays inside it, Escape asks to close, and focus goes back to `returnFocus`
 * (else to what had focus when it opened) when it leaves. `onClose` must be safe to call twice.
 */
export function Modal({
  labelledBy,
  onClose,
  returnFocus,
  children,
}: {
  labelledBy: string;
  onClose(): void;
  returnFocus?: RefObject<HTMLElement | null>;
  children: ReactNode;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });

  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const back = returnFocus?.current ?? opener;
    const node = panel.current;
    const controls = () => Array.from(node?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? []);
    (controls()[0] ?? node)?.focus({ preventScroll: true });
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        close.current();
      } else if (event.key === "Tab") {
        const items = controls();
        const target = wrapFocus(
          items.indexOf(document.activeElement as HTMLElement),
          items.length,
          event.shiftKey,
        );
        if (target !== null) {
          event.preventDefault();
          items[target]?.focus();
        } else if (items.length === 0) {
          event.preventDefault();
        }
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      if (back?.isConnected) back.focus({ preventScroll: true });
    };
  }, [returnFocus]);

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={transitions.dialog}
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/50 p-4 pt-[8vh]"
    >
      <motion.div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby={labelledBy}
        tabIndex={-1}
        initial={{ opacity: 0, y: 12, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: 12, scale: 0.98 }}
        transition={transitions.dialog}
        className="w-full max-w-xl rounded-2xl bg-white text-neutral-900 shadow-2xl outline-none dark:bg-neutral-900 dark:text-neutral-100"
      >
        {children}
      </motion.div>
    </motion.div>
  );
}

"use client";

import { AnimatePresence } from "motion/react";
import { useRef, useState } from "react";
import { ForgetDialog } from "./forget-dialog";

/** The red-edged box at the bottom of My Profile. `onForget` runs once the profile has been deleted. */
export function DangerZone({ onForget }: { onForget(): void }) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  return (
    <section aria-labelledby="danger-zone" className="flex flex-col gap-2">
      <h2 id="danger-zone" className="text-sm font-semibold text-red-800 dark:text-red-300">
        Danger zone
      </h2>
      <div className="flex flex-wrap items-center gap-4 rounded-2xl border border-red-300 bg-white px-4 py-3.5 dark:border-red-900 dark:bg-neutral-950">
        <div className="min-w-0 flex-1">
          <p className="font-semibold">Forget my profile</p>
          <p className="text-sm text-neutral-700 dark:text-neutral-300">
            Deletes your sizes, season, gender, country and your conversations. This cannot be
            undone.
          </p>
        </div>
        <button
          ref={trigger}
          type="button"
          onClick={() => setOpen(true)}
          className="rounded-xl border border-red-800 px-4 py-2 text-sm font-medium text-red-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-red-800 dark:border-red-300 dark:text-red-300"
        >
          Forget my profile
        </button>
      </div>
      <AnimatePresence>
        {open && (
          <ForgetDialog
            onForget={onForget}
            returnFocus={trigger}
            onClose={() => {
              trigger.current?.focus();
              setOpen(false);
            }}
          />
        )}
      </AnimatePresence>
    </section>
  );
}

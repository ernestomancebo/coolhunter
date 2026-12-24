"use client";

import { AnimatePresence } from "motion/react";
import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { ForgetDialog } from "./forget-dialog";

/** The red-edged box at the bottom of My Profile. `onForget` runs once the profile has been deleted. */
export function DangerZone({ onForget }: { onForget(): void }) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  return (
    <section aria-labelledby="danger-zone" className="flex flex-col gap-2">
      <h2 id="danger-zone" className="text-sm font-semibold text-danger">
        Danger zone
      </h2>
      <div className="flex flex-wrap items-center gap-4 rounded-card border border-danger/40 bg-surface p-4">
        <div className="min-w-0 flex-1">
          <p className="font-semibold">Forget my profile</p>
          <p className="text-sm text-muted">
            Deletes your sizes, season, gender, country and your conversations. This cannot be
            undone.
          </p>
        </div>
        <Button ref={trigger} variant="danger-quiet" onClick={() => setOpen(true)}>
          Forget my profile
        </Button>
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

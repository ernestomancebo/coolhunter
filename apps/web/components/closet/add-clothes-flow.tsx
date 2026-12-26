"use client";

import { AnimatePresence, motion } from "motion/react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { hasUnsent, type Step, type WizardState } from "@/lib/add-clothes-controller";
import type { ClosetView } from "@/lib/closet";
import { transitions, variants } from "@/lib/motion";
import { useAddClothes } from "@/lib/use-add-clothes";
import { CheckStep } from "./check-step";
import { GarmentGrid } from "./garment-grid";
import { PicturesStep } from "./pictures-step";
import { UploadStep } from "./upload-step";

const HEADINGS: Record<Exclude<Step, "done">, string> = {
  upload: "Add clothes",
  worn: "Do you still wear these?",
  fits: "How do they fit?",
  pictures: "Keep the pictures of your clothes?",
  check: "Here is what we found",
};

/** Whether a grid holds taps the server has not been told of, on this step or an earlier one. */
export function hasUnsavedTaps({
  items,
  worn,
  poorFit,
  closet,
}: Pick<WizardState, "items" | "worn" | "poorFit" | "closet">): boolean {
  return items.some(({ id }) => {
    if (!id) return false;
    const owner = closet.garments.find((g) => g.id === id)?.owner;
    return (
      worn.has(id) !== (owner?.still_wears?.value ?? false) ||
      poorFit.has(id) !== (owner?.fit?.value === "poor")
    );
  });
}

/** Has the browser ask before the tab closes or reloads, until the returned cleanup is run. */
export function warnBeforeUnload(target: EventTarget): () => void {
  const unload = (event: Event) => event.preventDefault();
  target.addEventListener("beforeunload", unload);
  return () => target.removeEventListener("beforeunload", unload);
}

/** The full-screen "Add clothes" wizard, framed like the style quiz. */
export function AddClothesFlow({
  initial,
  returnTo,
  again = false,
}: {
  initial: ClosetView;
  returnTo: string;
  /** Asks the two questions again, about every garment. */
  again?: boolean;
}) {
  const router = useRouter();
  const { state, controller } = useAddClothes(initial, again);
  const { step, items, busy, closet } = state;

  // the pictures question is a step only for someone who had not answered it
  const [steps] = useState<Step[]>(() =>
    state.again
      ? ["worn", "fits"]
      : initial.keep_pictures === null
        ? ["upload", "worn", "fits", "pictures", "check"]
        : ["upload", "worn", "fits", "check"],
  );
  const shown = step === "done" ? (state.again ? "fits" : "check") : step;
  const number = Math.max(steps.indexOf(shown), 0) + 1;
  const label = `Step ${number} of ${steps.length}`;
  const percent = (number / steps.length) * 100;

  const unsent = items.some((item) => item.upload !== "sent");
  const [confirmingExit, setConfirmingExit] = useState(false);
  // not to the cleanup, which would send an unfinished closet straight back here
  const exit = () => router.replace("/closet");
  const unqueued = hasUnsent(state);
  const requestExit = () => (unqueued || hasUnsavedTaps(state) ? setConfirmingExit(true) : exit());
  useEffect(() => (unqueued ? warnBeforeUnload(window) : undefined), [unqueued]);

  // Focus follows the step: the new heading takes it on a change, never on first mount.
  const heading = useRef<HTMLHeadingElement | null>(null);
  const mounted = useRef(false);
  useEffect(() => {
    if (mounted.current) heading.current?.focus({ preventScroll: true });
    mounted.current = true;
  }, [shown]);

  useEffect(() => {
    if (step === "done") router.replace(returnTo);
  }, [step, returnTo, router]);

  const nextDisabled =
    busy ||
    ((step === "upload" || step === "check") && unsent) ||
    (step === "upload" && !items.length);

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex flex-col gap-3 px-4 pt-4 sm:px-8">
        <div className="flex items-center justify-between gap-3">
          <p className="text-sm text-muted">{label}</p>
          <Button variant="quiet" onClick={requestExit}>
            Exit
          </Button>
        </div>
        <div
          role="progressbar"
          aria-label="Add clothes progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          aria-valuetext={label}
          className="h-1.5 w-full overflow-hidden rounded-full bg-raised"
        >
          <motion.div
            className="h-full rounded-full bg-fg"
            initial={false}
            animate={{ width: `${percent}%` }}
            transition={transitions.step}
          />
        </div>
      </header>
      <main className="relative mx-auto flex w-full max-w-3xl flex-1 flex-col justify-center overflow-x-hidden px-4 py-8 sm:px-8">
        <AnimatePresence mode="popLayout" initial={false} custom={state.direction}>
          <motion.section
            key={shown}
            custom={state.direction}
            variants={variants.step}
            initial="enter"
            animate="center"
            exit="exit"
            transition={transitions.step}
            className="flex flex-col items-center gap-6 p-1"
          >
            <h1
              tabIndex={-1}
              ref={(node) => {
                if (node) heading.current = node;
              }}
              className="text-center text-2xl font-semibold outline-none"
            >
              {HEADINGS[shown]}
            </h1>
            {shown === "upload" && (
              <UploadStep
                items={items}
                intro={initial.garments.length === 0}
                disabled={busy}
                onAdd={controller.add}
                onRemove={controller.removeItem}
                onRetry={controller.retry}
              />
            )}
            {(shown === "worn" || shown === "fits") && (
              <>
                <p className="text-center text-sm text-muted">
                  {shown === "worn"
                    ? "Tap everything you still wear."
                    : "Tap anything that doesn't fit well."}
                </p>
                {shown === "worn" && !state.again && (
                  <Button disabled={busy} onClick={controller.allNew}>
                    These are new
                  </Button>
                )}
                <GarmentGrid
                  label={state.again ? "Your clothes" : "Your photos"}
                  asFound={state.again}
                  items={items.filter((item) => !item.carried)}
                  garments={closet.garments}
                  selected={shown === "worn" ? state.worn : state.poorFit}
                  disabled={busy}
                  onToggle={shown === "worn" ? controller.toggleWorn : controller.togglePoorFit}
                />
              </>
            )}
            {shown === "pictures" && (
              <PicturesStep
                disabled={busy}
                onChoose={controller.choosePictures}
                onSkip={controller.next}
              />
            )}
            {shown === "check" && (
              <CheckStep
                garments={closet.garments}
                items={items}
                disabled={busy}
                onFix={controller.fix}
                onRetake={controller.retake}
                onRetry={controller.retry}
                onTryAgain={controller.tryAgain}
                onAddMore={controller.addMore}
              />
            )}
          </motion.section>
        </AnimatePresence>
        {state.error && (
          <p role="alert" className="mt-6 text-center text-sm text-danger">
            {state.error}
          </p>
        )}
      </main>
      <footer className="flex items-center justify-between gap-3 px-4 pb-6 sm:px-8">
        {(step === "upload" && state.more) ||
        (step === "worn" && !state.again) ||
        step === "fits" ||
        (step === "pictures" && items.length > 0) ? (
          <Button disabled={busy} onClick={controller.back}>
            Back
          </Button>
        ) : (
          <span />
        )}
        {shown !== "pictures" && (
          <Button variant="primary" disabled={nextDisabled} onClick={controller.next}>
            {busy ? "Working..." : shown === "check" ? "Done" : "Next"}
          </Button>
        )}
      </footer>
      {state.confirmNoneWorn && (
        <ConfirmDialog
          title="You don't wear any of these?"
          confirmLabel="I wear none of them"
          cancelLabel="Go back"
          busy={busy}
          onCancel={controller.back}
          onConfirm={controller.next}
        >
          Nothing is selected, so each one would be saved as no longer worn.
        </ConfirmDialog>
      )}
      {confirmingExit && (
        <ConfirmDialog
          title="Leave Add clothes?"
          confirmLabel="Leave"
          onCancel={() => setConfirmingExit(false)}
          onConfirm={exit}
        >
          Answers you have already moved past are saved, and photos that have uploaded are still
          read. Taps not yet saved, and photos not yet uploaded, may be lost.
        </ConfirmDialog>
      )}
    </div>
  );
}

"use client";

import { AnimatePresence } from "motion/react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef } from "react";
import { Modal } from "@/components/modal";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import type { GarmentView } from "@/lib/closet";
import type { ClosetController, ClosetState } from "@/lib/closet-controller";
import { answered, garmentNames, refused, VERDICT_LABELS } from "@/lib/closet-groups";
import { SELFIE_CONTENT_TYPES } from "@/lib/selfie";
import { FAILED_COPY, RETAKE_COPY } from "./check-step";
import { GarmentEditor } from "./garment-editor";
import { GarmentPicture } from "./garment-picture";

export const CARDS = "grid w-full gap-3 sm:grid-cols-2";

function Retake({
  garment,
  name,
  controller,
  disabled,
}: {
  garment: GarmentView;
  name: string;
  controller: ClosetController;
  disabled: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  const isPrint = useRef(false);
  const choose = (print: boolean) => {
    isPrint.current = print;
    input.current?.click();
  };
  return (
    <>
      <input
        ref={input}
        type="file"
        hidden
        aria-label="Choose a new photo"
        accept={SELFIE_CONTENT_TYPES.join(",")}
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) controller.retake(garment.id, file, isPrint.current);
          e.target.value = "";
        }}
      />
      <Button aria-label={`Retake: ${name}`} disabled={disabled} onClick={() => choose(false)}>
        Retake
      </Button>
      {garment.retake_reason === "person" && (
        <Button
          variant="quiet"
          aria-label={`It's a print: ${name}`}
          disabled={disabled}
          onClick={() => choose(true)}
        >
          It&apos;s a print
        </Button>
      )}
    </>
  );
}

/** One garment: what is known of it and what can be done. `manage` adds what My closet offers. */
export function GarmentCard({
  garment,
  name,
  controller,
  disabled,
  manage = false,
}: {
  garment: GarmentView;
  name: string;
  controller: ClosetController;
  disabled: boolean;
  manage?: boolean;
}) {
  const { id, judgement, owner, reading, stuck } = garment;
  const bad = refused(garment);
  const action = (label: string, onClick: () => void, variant?: "quiet" | "danger-quiet") => (
    <Button
      variant={variant}
      aria-label={`${label}: ${name}`}
      disabled={disabled}
      onClick={onClick}
    >
      {label}
    </Button>
  );
  return (
    <li className="flex min-w-0 items-start gap-3 rounded-card bg-raised p-3 text-sm">
      <span className="block size-20 shrink-0">
        <GarmentPicture garment={garment} />
      </span>
      <div className="flex min-w-0 flex-1 flex-col items-start gap-2">
        <p className="font-medium">{name}</p>
        {bad && (
          <p>
            {reading === "needs_retake" && garment.retake_reason
              ? RETAKE_COPY[garment.retake_reason]
              : FAILED_COPY}
          </p>
        )}
        {reading === "queued" && <p>Working on it</p>}
        {manage && !bad && !answered(garment) && <p className="text-muted">Two quick questions</p>}
        {judgement && (
          <>
            {manage && <p className="font-medium">{VERDICT_LABELS[judgement.verdict]}</p>}
            <p>{judgement.reason}</p>
            {judgement.tip && <p className="text-muted">{judgement.tip.text}</p>}
          </>
        )}
        <div className="flex flex-wrap gap-2">
          {bad && (
            <Retake garment={garment} name={name} controller={controller} disabled={disabled} />
          )}
          {reading === "queued" && stuck && action("Try again", () => controller.tryAgain(id))}
          {!bad &&
            !answered(garment) &&
            action("Answer", () => controller.open({ kind: "answer", id }))}
          {judgement &&
            (owner.keep_anyway
              ? action("Undo keep anyway", () => controller.keep(id, false))
              : action("Keep anyway", () => controller.keep(id, true)))}
          {manage &&
            reading === "ready" &&
            action("Edit", () => controller.open({ kind: "edit", id }))}
          {manage &&
            !bad &&
            answered(garment) &&
            action("Answer again", () => controller.open({ kind: "answer", id }), "quiet")}
          {manage &&
            action("Delete", () => controller.open({ kind: "delete", id }), "danger-quiet")}
        </div>
      </div>
    </li>
  );
}

const SENDING = "Sending. Stay on this page until it has gone.";

/** The new photos on their way for refused garments. */
export function Sends({
  sends,
  controller,
}: {
  sends: ClosetState["sends"];
  controller: ClosetController;
}) {
  const said = (send: ClosetState["sends"][number]) => {
    if (send.status === "sent") return "Sent. Waiting for it to show.";
    return send.error ? `${send.error} Stay on this page to send it again.` : SENDING;
  };
  return (
    <>
      {/* rendered with nothing to say, so that what comes later is read out */}
      <p role="status" className="sr-only">
        {sends.map((send) => `${send.name}: ${said(send)}`).join(" ")}
      </p>
      {sends.length > 0 && (
        <ul className={CARDS}>
          {sends.map((send) => (
            <li
              key={send.id}
              className="flex flex-col items-start gap-2 rounded-card bg-raised p-3 text-sm"
            >
              <p className="font-medium">{send.name}</p>
              <p>{said(send)}</p>
              {send.status === "failed" && (
                <Button
                  aria-label={`Send again: ${send.name}`}
                  onClick={() => controller.sendAgain(send.id)}
                >
                  Send again
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/** What a change did, and what went wrong. The notice takes focus, since its card may be gone. */
export function Said({ notice, error }: { notice: string; error: string | null }) {
  const node = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (notice) node.current?.focus({ preventScroll: true });
  }, [notice]);
  return (
    <>
      <p ref={node} role="status" tabIndex={-1} className="text-sm text-muted empty:sr-only">
        {notice}
      </p>
      <p role="alert" className="text-sm text-danger empty:sr-only">
        {error}
      </p>
    </>
  );
}

/** Holds a person on the page, or asks, while a new photo has not gone. */
function useLeaveGuard(sends: ClosetState["sends"], controller: ClosetController) {
  const unsent = sends.some((s) => s.status !== "sent");
  useEffect(() => {
    if (!unsent) return;
    // closing the tab or reloading stops the upload
    const unload = (event: BeforeUnloadEvent) => event.preventDefault();
    // before the link's own handler, which leaves a prevented click alone
    const click = (event: MouseEvent) => {
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey) return;
      const link = (event.target as Element).closest?.("a[href]") as HTMLAnchorElement | null;
      if (!link || link.target === "_blank" || link.origin !== window.location.origin) return;
      const href = `${link.pathname}${link.search}`;
      if (controller.askToLeave(href)) event.preventDefault();
    };
    window.addEventListener("beforeunload", unload);
    window.addEventListener("click", click, true);
    return () => {
      window.removeEventListener("beforeunload", unload);
      window.removeEventListener("click", click, true);
    };
  }, [unsent, controller]);
}

function Choice({
  legend,
  name,
  options,
  initial,
}: {
  legend: string;
  name: string;
  options: readonly [value: string, label: string][];
  initial: string | undefined;
}) {
  return (
    <fieldset className="flex flex-col gap-1">
      <legend className="mb-1 text-sm font-medium">{legend}</legend>
      {options.map(([value, label]) => (
        <label key={value} className="flex min-h-11 items-center gap-3 text-base">
          <input
            type="radio"
            name={name}
            value={value}
            required
            defaultChecked={initial === value}
            className="size-5 accent-current"
          />
          {label}
        </label>
      ))}
    </fieldset>
  );
}

/** The two questions for one garment. */
function AnswerDialog({
  garment,
  name,
  controller,
  busy,
  error,
}: {
  garment: GarmentView;
  name: string;
  controller: ClosetController;
  busy: boolean;
  error: string | null;
}) {
  const titleId = useId();
  const { still_wears: worn, fit } = garment.owner;
  return (
    <Modal labelledBy={titleId} onClose={controller.close}>
      <form
        className="flex flex-col gap-4 p-6"
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          void controller.answer(
            garment.id,
            data.get("worn") === "yes",
            data.get("fit") === "poor" ? "poor" : "good",
          );
        }}
      >
        <h2 id={titleId} className="text-xl font-semibold">
          {name}
        </h2>
        <Choice
          legend="Do you still wear it?"
          name="worn"
          options={[
            ["yes", "Yes"],
            ["no", "No"],
          ]}
          initial={worn ? (worn.value ? "yes" : "no") : undefined}
        />
        <Choice
          legend="How does it fit?"
          name="fit"
          options={[
            ["good", "It fits well"],
            ["poor", "It doesn't fit well"],
          ]}
          initial={fit?.value}
        />
        <p role="alert" className="text-sm text-danger empty:sr-only">
          {error}
        </p>
        <div className="flex justify-end gap-3">
          <Button onClick={controller.close}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={busy}>
            Save
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/** Whichever question the screen is asking. */
export function ClosetDialogs({
  state,
  controller,
}: {
  state: ClosetState;
  controller: ClosetController;
}) {
  const { dialog, busy, closet, error, sends } = state;
  const router = useRouter();
  useLeaveGuard(sends, controller);
  const garment =
    dialog && "id" in dialog ? closet.garments.find((g) => g.id === dialog.id) : undefined;
  const name = garment ? garmentNames(closet.garments).get(garment.id)! : "";
  return (
    <AnimatePresence>
      {dialog?.kind === "delete" && garment && (
        <ConfirmDialog
          tone="danger"
          title={`Delete ${name}?`}
          confirmLabel="Delete"
          cancelLabel="Keep it"
          busy={busy}
          onCancel={controller.close}
          onConfirm={controller.confirm}
        >
          Its description and picture are deleted. This can&apos;t be undone.
        </ConfirmDialog>
      )}
      {dialog?.kind === "pictures-off" && (
        <ConfirmDialog
          tone="danger"
          title="Turn pictures off?"
          confirmLabel="Turn them off"
          cancelLabel="Keep them"
          busy={busy}
          onCancel={controller.close}
          onConfirm={controller.confirm}
        >
          The saved cut-out pictures of your clothes are deleted and no new ones are kept. The
          written descriptions stay. You can&apos;t turn them back on here.
        </ConfirmDialog>
      )}
      {dialog?.kind === "leave" && (
        <ConfirmDialog
          title="Leave with a photo unsent?"
          confirmLabel="Leave"
          cancelLabel="Stay on this page"
          onCancel={controller.close}
          onConfirm={() => {
            controller.close();
            router.push(dialog.href);
          }}
        >
          We&apos;ll try once more as you go. If it still doesn&apos;t arrive, you&apos;ll need to
          take the photo again.
        </ConfirmDialog>
      )}
      {dialog?.kind === "answer" && garment && (
        <AnswerDialog
          garment={garment}
          name={name}
          controller={controller}
          busy={busy}
          error={error}
        />
      )}
      {dialog?.kind === "edit" && garment && (
        <GarmentEditor
          garment={garment}
          onSave={(change) => void controller.change(garment.id, change)}
          onClose={controller.close}
        />
      )}
    </AnimatePresence>
  );
}

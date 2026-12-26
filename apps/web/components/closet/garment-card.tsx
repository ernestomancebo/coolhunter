"use client";

import { AnimatePresence } from "motion/react";
import { useId, useRef } from "react";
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

/** The new photos on their way for refused garments. */
export function Sends({
  sends,
  controller,
}: {
  sends: ClosetState["sends"];
  controller: ClosetController;
}) {
  if (!sends.length) return null;
  return (
    <ul className={CARDS}>
      {sends.map((send) => (
        <li
          key={send.id}
          className="flex flex-col items-start gap-2 rounded-card bg-raised p-3 text-sm"
        >
          <p className="font-medium">{send.name}</p>
          <p role="status">{send.error ?? "Sending. Keep the app open."}</p>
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
  );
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
}: {
  garment: GarmentView;
  name: string;
  controller: ClosetController;
  busy: boolean;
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
  const { dialog, busy, closet } = state;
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
          written descriptions stay.
        </ConfirmDialog>
      )}
      {dialog?.kind === "answer" && garment && (
        <AnswerDialog garment={garment} name={name} controller={controller} busy={busy} />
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

"use client";

import { useEffect, useRef } from "react";
import { Button } from "@/components/ui/button";
import { AT_A_TIME, type Item } from "@/lib/add-clothes-controller";
import { SELFIE_CONTENT_TYPES } from "@/lib/selfie";
import { PhotoPreview } from "./garment-picture";

const STATUS: Record<Item["upload"], string> = {
  waiting: "Waiting",
  sending: "Sending",
  sent: "Uploaded",
  failed: "Not sent",
};

/** Which photo takes focus after one is removed: the one now in its place, or the last. */
export function focusAfterRemove(removed: number, remaining: number): number | null {
  return remaining ? Math.min(removed, remaining - 1) : null;
}

/** Choosing the photos and watching them go. */
export function UploadStep({
  items,
  intro,
  disabled,
  onAdd,
  onRemove,
  onRetry,
}: {
  items: Item[];
  /** Said the first time only: what is kept of the photos. */
  intro: boolean;
  disabled: boolean;
  onAdd(files: File[]): void;
  onRemove(index: number): void;
  onRetry(index: number): void;
}) {
  const pick = useRef<HTMLInputElement>(null);
  const root = useRef<HTMLDivElement>(null);
  // the button that had focus goes with its photo, so focus is handed on
  const removed = useRef<number | null>(null);
  useEffect(() => {
    const index = removed.current;
    removed.current = null;
    if (index === null) return;
    const next = focusAfterRemove(index, items.length);
    const buttons = root.current?.querySelectorAll<HTMLButtonElement>("[data-remove]");
    const add = root.current?.querySelector<HTMLButtonElement>("[data-add]");
    const target = [next === null ? null : buttons?.[next], add].find((b) => b && !b.disabled);
    (target ?? root.current)?.focus();
  }, [items.length]);
  const sending = items.some((i) => i.upload === "waiting" || i.upload === "sending");
  const allSent = items.length > 0 && items.every((i) => i.upload === "sent");
  return (
    <div
      ref={root}
      tabIndex={-1}
      className="flex w-full flex-col items-center gap-4 text-center outline-none"
    >
      {intro && (
        <p className="max-w-md rounded-tile bg-raised p-4 text-sm">
          We keep a written description of each garment. We delete your photos once we&apos;ve read
          them. If you say yes, we keep a cut-out picture of each garment.
        </p>
      )}
      <p className="max-w-md text-sm text-muted">
        One garment per photo. Lay each garment flat on a plain surface of a different colour. Flat
        works better than a hanger.
      </p>
      <input
        ref={pick}
        type="file"
        hidden
        multiple
        aria-label="Choose photos"
        accept={SELFIE_CONTENT_TYPES.join(",")}
        onChange={(e) => {
          onAdd(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />
      <Button
        data-add
        variant={items.length ? "secondary" : "primary"}
        disabled={disabled}
        onClick={() => pick.current?.click()}
      >
        {items.length ? "Add more photos" : "Choose photos"}
      </Button>
      <p className="text-xs text-muted">
        JPEG, PNG, WebP or HEIC, up to 10 MB each, {AT_A_TIME} at a time
      </p>
      <p role="status" className="text-sm font-medium">
        {sending && "Keep the app open while your photos upload."}
        {allSent && "All uploaded. You can close this, and we'll have your closet ready shortly."}
      </p>
      {items.length > 0 && (
        <ul className="grid w-full grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {items.map((item, index) => (
            <li key={item.preview ?? item.id} className="flex min-w-0 flex-col gap-2">
              <span className="block aspect-square w-full rounded-card bg-raised p-2">
                <PhotoPreview src={item.preview} number={index + 1} />
              </span>
              <span className="text-xs text-muted">
                Photo {index + 1}: {item.error ?? STATUS[item.upload]}
              </span>
              <span className="flex flex-wrap justify-center gap-2">
                {item.upload === "failed" && (
                  <Button
                    aria-label={`Try again, photo ${index + 1}`}
                    onClick={() => onRetry(index)}
                  >
                    Try again
                  </Button>
                )}
                <Button
                  data-remove
                  variant="quiet"
                  aria-label={`Remove photo ${index + 1}`}
                  disabled={disabled}
                  onClick={() => {
                    removed.current = index;
                    onRemove(index);
                  }}
                >
                  Remove
                </Button>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

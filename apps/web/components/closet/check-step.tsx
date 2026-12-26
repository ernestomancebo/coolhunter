"use client";

import { AnimatePresence } from "motion/react";
import { type ReactNode, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import type { Item } from "@/lib/add-clothes-controller";
import type { GarmentChange, GarmentView, RetakeReason } from "@/lib/closet";
import { typeLabel } from "@/lib/closet-types";
import { SELFIE_CONTENT_TYPES } from "@/lib/selfie";
import { GarmentEditor } from "./garment-editor";
import { GarmentPicture, PhotoPreview } from "./garment-picture";

export const RETAKE_COPY: Record<RetakeReason, string> = {
  person: "Photograph the garment on its own.",
  too_alike: "Try a surface in a different colour.",
  unreadable: "We couldn't open this photo.",
};
export const FAILED_COPY = "We couldn't read this photo.";

function Card({
  number,
  picture,
  children,
}: {
  number: number;
  picture: ReactNode;
  children: ReactNode;
}) {
  return (
    <li className="flex min-w-0 flex-col items-center gap-2 rounded-card bg-raised p-2 text-center text-sm">
      <span className="block aspect-square w-full">{picture}</span>
      <span className="text-xs text-muted">Photo {number}</span>
      {children}
    </li>
  );
}

/** A refused or failed garment: why, and a new photo for it. */
function Refused({
  garment,
  number,
  disabled,
  onRetake,
}: {
  garment: GarmentView;
  number: number;
  disabled: boolean;
  onRetake(file: File, isPrint: boolean): void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const isPrint = useRef(false);
  const choose = (print: boolean) => {
    isPrint.current = print;
    input.current?.click();
  };
  const reason =
    garment.reading === "needs_retake" && garment.retake_reason
      ? RETAKE_COPY[garment.retake_reason]
      : FAILED_COPY;
  return (
    <>
      <p>{reason}</p>
      <input
        ref={input}
        type="file"
        hidden
        aria-label="Choose a new photo"
        accept={SELFIE_CONTENT_TYPES.join(",")}
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) onRetake(file, isPrint.current);
          e.target.value = "";
        }}
      />
      <Button
        aria-label={`Retake, photo ${number}`}
        disabled={disabled}
        onClick={() => choose(false)}
      >
        Retake
      </Button>
      {garment.retake_reason === "person" && (
        <Button
          variant="quiet"
          aria-label={`It's a print, photo ${number}`}
          disabled={disabled}
          onClick={() => choose(true)}
        >
          It&apos;s a print
        </Button>
      )}
    </>
  );
}

/** What was found for the photos just added, with the ones still on their way. */
export function CheckStep({
  garments,
  items,
  disabled,
  onFix,
  onRetake,
  onRetry,
  onTryAgain,
  onAddMore,
}: {
  garments: GarmentView[];
  items: Item[];
  disabled: boolean;
  onFix(id: string, change: GarmentChange): void;
  onRetake(id: string, file: File, isPrint: boolean): void;
  onRetry(index: number): void;
  onTryAgain(id: string): void;
  onAddMore(): void;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const edited = garments.find((g) => g.id === editing);
  // a card is numbered as its photo was in the grids; one with no photo here is numbered after them
  const fresh = garments.filter((g) => !g.owner.checked && g.reading !== "reserved");
  let extra = items.length;
  const found = fresh.map((garment) => {
    const index = items.findIndex((item) => item.id === garment.id);
    const number = index < 0 ? ++extra : index + 1;
    return { number, garment, item: items[index] };
  });
  const known = new Set(garments.map((g) => g.id));
  const coming = items.flatMap((item, index) =>
    item.id && known.has(item.id) ? [] : [{ number: index + 1, garment: undefined, item }],
  );
  const cards = [...found, ...coming].sort((a, b) => a.number - b.number);
  const reading =
    fresh.filter((g) => g.reading === "queued").length +
    coming.filter(({ item }) => item.upload === "sent").length;
  return (
    <>
      <p role="status" className="text-sm text-muted">
        {reading === 1 && "1 photo is still being read."}
        {reading > 1 && `${reading} photos are still being read.`}
      </p>
      <ul className="grid w-full grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
        {cards.map(({ number, garment, item }) => {
          const key = garment?.id ?? item?.id ?? item?.preview;
          if (!garment) {
            return (
              <Card
                key={key}
                number={number}
                picture={<PhotoPreview src={item?.preview ?? null} number={number} />}
              >
                {item?.upload === "failed" ? (
                  <>
                    <p>{item.error}</p>
                    <Button
                      aria-label={`Try again, photo ${number}`}
                      onClick={() => onRetry(number - 1)}
                    >
                      Try again
                    </Button>
                  </>
                ) : (
                  <p>{item?.upload === "sent" ? "Working on it" : "Sending. Keep the app open."}</p>
                )}
              </Card>
            );
          }
          const { type } = garment.kind;
          // what was not made out is told apart by the person's own photo, while it is here
          const picture =
            item?.preview && (garment.reading !== "ready" || (!type && !garment.has_picture)) ? (
              <PhotoPreview src={item.preview} number={number} />
            ) : (
              <GarmentPicture garment={garment} />
            );
          if (garment.reading === "queued") {
            return (
              <Card key={key} number={number} picture={picture}>
                <p>Working on it</p>
                {garment.stuck && (
                  <Button
                    aria-label={`Try again, photo ${number}`}
                    disabled={disabled}
                    onClick={() => onTryAgain(garment.id)}
                  >
                    Try again
                  </Button>
                )}
              </Card>
            );
          }
          if (garment.reading !== "ready") {
            return (
              <Card key={key} number={number} picture={picture}>
                <Refused
                  garment={garment}
                  number={number}
                  disabled={disabled}
                  onRetake={(file, isPrint) => onRetake(garment.id, file, isPrint)}
                />
              </Card>
            );
          }
          const [main] = [...garment.look.colors].sort((a, b) => b.share - a.share);
          const name = type ? typeLabel(type) : "What is this?";
          return (
            <li key={key} className="min-w-0">
              <button
                type="button"
                aria-label={`Edit photo ${number}: ${name}${main ? `, ${main.name}` : ""}`}
                onClick={() => setEditing(garment.id)}
                className="flex size-full flex-col items-center gap-2 rounded-card bg-raised p-2 text-center text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg"
              >
                <span className="block aspect-square w-full">{picture}</span>
                <span className="text-xs text-muted">Photo {number}</span>
                <span className="font-medium">{name}</span>
                {main && <span className="text-muted">{main.name}</span>}
              </button>
            </li>
          );
        })}
      </ul>
      <Button disabled={disabled} onClick={onAddMore}>
        Add more clothes
      </Button>
      <AnimatePresence>
        {edited && (
          <GarmentEditor
            garment={edited}
            onSave={(change) => onFix(edited.id, change)}
            onClose={() => setEditing(null)}
          />
        )}
      </AnimatePresence>
    </>
  );
}

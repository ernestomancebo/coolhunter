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

const RETAKE_COPY: Record<RetakeReason, string> = {
  person: "Photograph the garment on its own.",
  too_alike: "Try a surface in a different colour.",
  unreadable: "We couldn't open this photo.",
};
const FAILED_COPY = "We couldn't read this photo.";

function Card({ picture, children }: { picture: ReactNode; children: ReactNode }) {
  return (
    <li className="flex min-w-0 flex-col items-center gap-2 rounded-card bg-raised p-2 text-center text-sm">
      <span className="block aspect-square w-full">{picture}</span>
      {children}
    </li>
  );
}

/** A refused or failed garment: why, and a new photo for it. */
function Refused({
  garment,
  disabled,
  onRetake,
}: {
  garment: GarmentView;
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
      <Button disabled={disabled} onClick={() => choose(false)}>
        Retake
      </Button>
      {garment.retake_reason === "person" && (
        <Button variant="quiet" disabled={disabled} onClick={() => choose(true)}>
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
}: {
  garments: GarmentView[];
  items: Item[];
  disabled: boolean;
  onFix(id: string, change: GarmentChange): void;
  onRetake(id: string, file: File, isPrint: boolean): void;
  onRetry(index: number): void;
  onTryAgain(id: string): void;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const edited = garments.find((g) => g.id === editing);
  const known = new Set(garments.map((g) => g.id));
  const fresh = garments.filter((g) => !g.owner.checked && g.reading !== "reserved");
  return (
    <>
      <ul className="grid w-full grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
        {fresh.map((garment) => {
          const picture = <GarmentPicture garment={garment} />;
          if (garment.reading === "queued") {
            return (
              <Card key={garment.id} picture={picture}>
                <p>Working on it</p>
                {garment.stuck && (
                  <Button disabled={disabled} onClick={() => onTryAgain(garment.id)}>
                    Try again
                  </Button>
                )}
              </Card>
            );
          }
          if (garment.reading !== "ready") {
            return (
              <Card key={garment.id} picture={picture}>
                <Refused
                  garment={garment}
                  disabled={disabled}
                  onRetake={(file, isPrint) => onRetake(garment.id, file, isPrint)}
                />
              </Card>
            );
          }
          const { type } = garment.kind;
          const [main] = [...garment.look.colors].sort((a, b) => b.share - a.share);
          return (
            <li key={garment.id} className="min-w-0">
              <button
                type="button"
                onClick={() => setEditing(garment.id)}
                className="flex size-full flex-col items-center gap-2 rounded-card bg-raised p-2 text-center text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg"
              >
                <span className="block aspect-square w-full">{picture}</span>
                <span className="font-medium">{type ? typeLabel(type) : "What is this?"}</span>
                {main && <span className="text-muted">{main.name}</span>}
                <span className="sr-only">Edit</span>
              </button>
            </li>
          );
        })}
        {items.map((item, index) => {
          if (item.id && known.has(item.id)) return null;
          return (
            <Card
              key={item.preview ?? item.id}
              picture={<PhotoPreview src={item.preview} number={index + 1} />}
            >
              {item.upload === "failed" ? (
                <>
                  <p>{item.error}</p>
                  <Button onClick={() => onRetry(index)}>Try again</Button>
                </>
              ) : (
                <p>{item.upload === "sent" ? "Working on it" : "Sending. Keep the app open."}</p>
              )}
            </Card>
          );
        })}
      </ul>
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

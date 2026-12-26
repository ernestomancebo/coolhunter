"use client";

import { Dress, Handbag, Hoodie, Pants, ShirtFolded, Sneaker, TShirt } from "@phosphor-icons/react";
import { IconHanger, IconJacket } from "@tabler/icons-react";
import { type ComponentType, type CSSProperties, useState } from "react";
import type { Family, GarmentView } from "@/lib/closet";

const ICONS: Record<Family, ComponentType<{ className?: string; style?: CSSProperties }>> = {
  top: TShirt,
  shirt: ShirtFolded,
  knit: Hoodie,
  jacket: IconJacket,
  coat: IconJacket,
  bottoms: Pants,
  one_piece: Dress,
  shoes: Sneaker,
  accessory: Handbag,
};

export const pictureUrl = (id: string) => `/api/closet/garments/${encodeURIComponent(id)}/picture`;

/** A garment's cutout, or else an outline icon for its family tinted with its main colour. */
export function GarmentPicture({ garment }: { garment: GarmentView }) {
  const [broken, setBroken] = useState(false);
  if (garment.has_picture && !broken) {
    return (
      // eslint-disable-next-line @next/next/no-img-element -- a private picture behind a signed-in route, not for next/image
      <img
        src={pictureUrl(garment.id)}
        alt=""
        className="size-full rounded-tile object-contain"
        onError={() => setBroken(true)}
      />
    );
  }
  const { family } = garment.kind;
  const Icon = family ? ICONS[family] : IconHanger;
  const [main] = [...garment.look.colors].sort((a, b) => b.share - a.share);
  // a pale colour needs a dark ground to be seen, and the other way round, in either theme
  const ground = !main ? "bg-bg text-fg" : main.lab[0] > 55 ? "bg-neutral-700" : "bg-neutral-100";
  return (
    <span
      data-family={family ?? "unknown"}
      className={`flex size-full items-center justify-center rounded-tile ${ground}`}
    >
      <Icon
        className="size-1/2"
        style={main ? { color: `lab(${main.lab.join(" ")})` } : undefined}
      />
    </span>
  );
}

/** A photo from the device; one the browser cannot draw (HEIC, say) is a numbered card. */
export function PhotoPreview({ src, number }: { src: string | null; number: number }) {
  const [broken, setBroken] = useState<string | null>(null);
  if (src && src !== broken) {
    return (
      // eslint-disable-next-line @next/next/no-img-element -- a local object URL
      <img
        src={src}
        alt=""
        className="size-full rounded-tile object-cover"
        onError={() => setBroken(src)}
      />
    );
  }
  return (
    <span
      data-card={number}
      aria-hidden="true"
      className="flex size-full items-center justify-center rounded-tile bg-bg text-2xl font-semibold text-fg"
    >
      {number}
    </span>
  );
}

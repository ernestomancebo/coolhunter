"use client";

import Image from "next/image";
import { createElement, useState, type ReactNode } from "react";
import { IconInfinity } from "@tabler/icons-react";
import {
  Champagne,
  Confetti,
  Cloud,
  Cube,
  Drop,
  Feather,
  Fire,
  Flower,
  GridFour,
  Handbag,
  Lightning,
  Needle,
  Nut,
  PaintRoller,
  Rectangle,
  Ruler,
  Shapes,
  SketchLogo,
  Sneaker,
  Sunglasses,
  TShirt,
  UserFocus,
  Watch,
  Wind,
  WaveSine,
  Wrench,
  type Icon,
} from "@phosphor-icons/react";
import { OuterIcon } from "@/components/profile/icons";
import { colourSwatch, quizIcon, type QuizIcon } from "@/lib/style-quiz-art";
import { materialTexture, styleQuizImage } from "@/lib/style-quiz-images";

/** Draws a Phosphor icon in the duotone weight the rest of the app uses. */
function duotone(Glyph: Icon): (className: string) => ReactNode {
  return function renderDuotone(className) {
    return createElement(Glyph, { weight: "duotone", className });
  };
}

const ICONS: Record<QuizIcon, (className: string) => ReactNode> = {
  Sneaker: duotone(Sneaker),
  Champagne: duotone(Champagne),
  Confetti: duotone(Confetti),
  Cloud: duotone(Cloud),
  Cube: duotone(Cube),
  SketchLogo: duotone(SketchLogo),
  Drop: duotone(Drop),
  Feather: duotone(Feather),
  Fire: duotone(Fire),
  Flower: duotone(Flower),
  GridFour: duotone(GridFour),
  Handbag: duotone(Handbag),
  Lightning: duotone(Lightning),
  Needle: duotone(Needle),
  Nut: duotone(Nut),
  PaintRoller: duotone(PaintRoller),
  Ruler: duotone(Ruler),
  Shapes: duotone(Shapes),
  Sunglasses: duotone(Sunglasses),
  TShirt: duotone(TShirt),
  UserFocus: duotone(UserFocus),
  Watch: duotone(Watch),
  Wind: duotone(Wind),
  WaveSine: duotone(WaveSine),
  Wrench: duotone(Wrench),
  Rectangle: (className) => <Rectangle weight="duotone" className={`${className} rotate-90`} />,
  Jacket: (className) => <OuterIcon className={className} />,
  Infinity: (className) => <IconInfinity className={className} stroke={1.5} />,
};

/** The placeholder art of an option: a texture, a swatch or an icon; null when it has none (a label-only tile). */
function placeholder(
  optionId: string,
): { background: string } | { icon: (className: string) => ReactNode } | null {
  const background = materialTexture(optionId) ?? colourSwatch(optionId);
  if (background) return { background };
  const icon = quizIcon(optionId);
  return icon ? { icon: ICONS[icon] } : null;
}

/** Whether an option has any tile to show; the card drops the tile and keeps the label when not. */
export function hasTile(optionId: string, label: string): boolean {
  return styleQuizImage(optionId, label).src !== null || placeholder(optionId) !== null;
}

/** The art of one quiz option: its photo when the manifest has one, else the placeholder tile. */
export function QuizImage({ optionId, label }: { optionId: string; label: string }) {
  const { src, alt } = styleQuizImage(optionId, label);
  const [failed, setFailed] = useState(false);
  if (src && !failed) {
    return (
      <div className="relative aspect-square w-full overflow-hidden rounded-xl">
        <Image
          src={src}
          alt={alt}
          fill
          sizes="144px"
          className="object-cover"
          onError={() => setFailed(true)}
        />
      </div>
    );
  }
  const art = placeholder(optionId);
  if (!art) return null;
  return (
    <div
      aria-hidden="true"
      className="flex aspect-square w-full items-center justify-center overflow-hidden rounded-xl bg-neutral-300/70 dark:bg-neutral-700/70"
      style={"background" in art ? { background: art.background } : undefined}
    >
      {"icon" in art && art.icon("size-3/5")}
    </div>
  );
}

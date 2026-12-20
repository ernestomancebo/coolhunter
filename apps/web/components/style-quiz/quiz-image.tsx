"use client";

import Image from "next/image";
import { useState, type ComponentType } from "react";
import type { IconProps } from "@phosphor-icons/react";
import {
  Barbell,
  Diamond,
  Dress,
  Flower,
  FlowerTulip,
  Handbag,
  Lightning,
  Magnet,
  Palette,
  Scissors,
  Skull,
  Sneaker,
  TShirt,
  Watch,
} from "@/components/profile/icons";
import { colourSwatch, quizIcon, type QuizIcon } from "@/lib/style-quiz-art";
import { materialTexture, styleQuizImage } from "@/lib/style-quiz-images";

const ICONS: Record<QuizIcon, ComponentType<IconProps>> = {
  barbell: Barbell,
  watch: Watch,
  diamond: Diamond,
  "flower-tulip": FlowerTulip,
  palette: Palette,
  lightning: Lightning,
  magnet: Magnet,
  sneaker: Sneaker,
  "t-shirt": TShirt,
  dress: Dress,
  flower: Flower,
  scissors: Scissors,
  skull: Skull,
  handbag: Handbag,
};

/** The placeholder art of an option: a texture, a swatch or an icon; null when it has none (a label-only tile). */
function placeholder(
  optionId: string,
): { background: string } | { Icon: ComponentType<IconProps> } | null {
  const background = materialTexture(optionId) ?? colourSwatch(optionId);
  if (background) return { background };
  const icon = quizIcon(optionId);
  return icon ? { Icon: ICONS[icon] } : null;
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
      {"Icon" in art && <art.Icon className="size-3/5" />}
    </div>
  );
}

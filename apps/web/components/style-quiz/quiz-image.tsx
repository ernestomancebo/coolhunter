"use client";

import Image from "next/image";
import { useState, type ComponentType } from "react";
import {
  type IconProps,
  IconArmchair,
  IconBlur,
  IconBodyScan,
  IconBolt,
  IconBulb,
  IconCloud,
  IconConfetti,
  IconCube,
  IconDiamond,
  IconFeather,
  IconFlame,
  IconFlower,
  IconGlassChampagne,
  IconGridPattern,
  IconHourglass,
  IconJacket,
  IconNeedleThread,
  IconRectangleVertical,
  IconRuler,
  IconShape2,
  IconShirtSport,
  IconSparkles,
  IconTexture,
  IconTie,
  IconTools,
  IconWaveSine,
  IconWind,
  IconZip,
} from "@tabler/icons-react";
import { colourSwatch, quizIcon, type QuizIcon } from "@/lib/style-quiz-art";
import { materialTexture, styleQuizImage } from "@/lib/style-quiz-images";

const ICONS: Record<QuizIcon, ComponentType<IconProps>> = {
  Armchair: IconArmchair,
  Hourglass: IconHourglass,
  GlassChampagne: IconGlassChampagne,
  Feather: IconFeather,
  Bulb: IconBulb,
  Bolt: IconBolt,
  Sparkles: IconSparkles,
  ShirtSport: IconShirtSport,
  Tie: IconTie,
  Jacket: IconJacket,
  Cloud: IconCloud,
  NeedleThread: IconNeedleThread,
  Flame: IconFlame,
  Diamond: IconDiamond,
  Wind: IconWind,
  Ruler: IconRuler,
  RectangleVertical: IconRectangleVertical,
  WaveSine: IconWaveSine,
  Shape2: IconShape2,
  Cube: IconCube,
  BodyScan: IconBodyScan,
  Tools: IconTools,
  GridPattern: IconGridPattern,
  Blur: IconBlur,
  Flower: IconFlower,
  Confetti: IconConfetti,
  Zip: IconZip,
  Texture: IconTexture,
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
      {"Icon" in art && <art.Icon className="size-3/5" stroke={1.5} />}
    </div>
  );
}

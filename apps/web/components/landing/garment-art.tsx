import {
  IconBottle,
  IconFlask2,
  IconJacket,
  IconPerfume,
  IconShirt,
  IconShirtSport,
} from "@tabler/icons-react";
import type { ComponentType } from "react";
import type { GarmentArt as Art } from "@/lib/landing-demo";

/** Paper behind every glyph, the same in both themes so the tints read the same. */
export const ART_PAPER = "#f3eee6";

type Glyph = ComponentType<{ size?: number | string; stroke?: number | string; color?: string }>;

/** Tabler's outline glyphs (MIT), one consistent stroke, standing in for product photos. */
const GLYPHS: Record<Art, Glyph> = {
  overshirt: IconShirt,
  vest: IconJacket,
  polo: IconShirtSport,
  tee: IconShirt,
  "bottle-square": IconPerfume,
  "bottle-tall": IconBottle,
  "bottle-round": IconFlask2,
};

/** Soft circles that read as a scent cloud behind a bottle: [left %, top %, size %, opacity]. */
const CLOUD: readonly (readonly [number, number, number, number])[] = [
  [58, 14, 46, 0.22],
  [22, 40, 34, 0.16],
  [66, 56, 28, 0.12],
];

/** A garment or bottle as a line glyph in the card's tint. Decorative: the card names it. */
export function GarmentArt({ art, tint }: { art: Art; tint: string }) {
  const Glyph = GLYPHS[art];
  const scent = art.startsWith("bottle");
  return (
    <div
      aria-hidden="true"
      className="relative flex h-full w-full items-center justify-center overflow-hidden"
    >
      {scent &&
        CLOUD.map(([left, top, size, opacity]) => (
          <span
            key={`${left}-${top}`}
            className="absolute rounded-full"
            style={{
              left: `${left}%`,
              top: `${top}%`,
              width: `${size}%`,
              aspectRatio: "1",
              backgroundColor: tint,
              opacity,
            }}
          />
        ))}
      <Glyph size="72%" stroke={1.1} color={tint} />
    </div>
  );
}

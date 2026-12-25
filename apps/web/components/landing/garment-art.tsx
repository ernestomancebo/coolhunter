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

/** A garment or bottle as a line glyph in the card's tint. Decorative: the card names it. */
export function GarmentArt({ art, tint }: { art: Art; tint: string }) {
  const Glyph = GLYPHS[art];
  return (
    <div aria-hidden="true" className="flex h-full w-full items-center justify-center">
      <Glyph size="72%" stroke={1.1} color={tint} />
    </div>
  );
}

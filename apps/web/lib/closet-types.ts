import type { Family } from "./closet";

/**
 * The closed lists the person picks from when fixing a garment. They mirror TYPES and COLOURS in the
 * API's domain/closet.py; a test holds the two together.
 */
export const GARMENT_TYPES: Readonly<Record<Family, readonly string[]>> = {
  top: ["t_shirt", "long_sleeve_tee", "tank_top", "polo", "blouse", "bodysuit", "crop_top"],
  shirt: ["shirt", "overshirt", "denim_shirt"],
  knit: ["sweater", "cardigan", "turtleneck", "knit_vest", "sweatshirt", "hoodie"],
  jacket: [
    "blazer",
    "suit_jacket",
    "denim_jacket",
    "leather_jacket",
    "bomber",
    "light_jacket",
    "waistcoat",
  ],
  coat: ["coat", "trench_coat", "parka", "puffer", "raincoat"],
  bottoms: [
    "jeans",
    "trousers",
    "chinos",
    "cargo_trousers",
    "leggings",
    "joggers",
    "shorts",
    "skirt",
  ],
  one_piece: ["dress", "jumpsuit"],
  shoes: [
    "sneakers",
    "loafers",
    "derby_shoes",
    "boots",
    "ankle_boots",
    "heels",
    "flats",
    "sandals",
  ],
  accessory: ["belt", "scarf", "hat", "cap", "bag", "tie", "gloves"],
};

export const FAMILY_LABELS: Readonly<Record<Family, string>> = {
  top: "Tops",
  shirt: "Shirts",
  knit: "Knitwear",
  jacket: "Jackets",
  coat: "Coats",
  bottoms: "Bottoms",
  one_piece: "Dresses and jumpsuits",
  shoes: "Shoes",
  accessory: "Accessories",
};

export const COLOUR_NAMES = [
  "black",
  "white",
  "ivory",
  "grey",
  "navy",
  "denim",
  "beige",
  "brown",
  "red",
  "burgundy",
  "pink",
  "orange",
  "yellow",
  "olive",
  "green",
  "teal",
  "light blue",
  "blue",
  "lilac",
  "purple",
] as const;

const SPELLED: Readonly<Record<string, string>> = { t_shirt: "T-shirt" };

/** A type as words: "denim_shirt" is "Denim shirt". */
export function typeLabel(type: string): string {
  const words = SPELLED[type] ?? type.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

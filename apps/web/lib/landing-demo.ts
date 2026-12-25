/**
 * The example conversations on the landing page. Every product, house and
 * colour is invented and labelled "Example". The reasons use only the shapes
 * the shopper really produces (a liked colour or material, a style archetype,
 * a palette shade); there is no price, stock, budget, score or "avoid" colour,
 * and fragrance cards carry no price either. The reply wording follows the
 * real phrasebook: it names the count and the filters, never a price or shop.
 */
export type GarmentArt =
  | "overshirt"
  | "vest"
  | "polo"
  | "tee"
  | "bottle-square"
  | "bottle-tall"
  | "bottle-round";

export type DemoCard = {
  name: string;
  sub: string;
  /** The line drawing standing in for a product photo, and its colour. */
  art: GarmentArt;
  tint: string;
  /** What the card says about the fit, at most three, like the real cards. */
  why: readonly string[];
};

export type DemoScene = {
  id: "tops" | "colours" | "perfume";
  chip: string;
  ask: string;
  reply: string;
  cards: readonly DemoCard[];
  /** Palette groups, shown like the real colour study; used instead of cards. */
  swatches?: readonly { label: string; colours: readonly { name: string; hex: string }[] }[];
};

export const DEMO_SCENES: readonly DemoScene[] = [
  {
    id: "tops",
    chip: "A top in my size",
    ask: "Show me a top in my size.",
    reply: "I found 3 tops in size M, in colours from your palette.",
    cards: [
      {
        name: "Linen overshirt",
        sub: "Example product",
        art: "overshirt",
        tint: "#8a6a3f",
        why: ["Khaki is in your palette", "You like linen"],
      },
      {
        name: "Quilted vest",
        sub: "Example product",
        art: "vest",
        tint: "#4b5a3c",
        why: ["Olive is in your palette", "Matches your Classic style"],
      },
      {
        name: "Rust jersey tee",
        sub: "Example product",
        art: "polo",
        tint: "#7a4a2a",
        why: ["Rust is in your palette"],
      },
    ],
  },
  {
    id: "colours",
    chip: "Which colours suit me?",
    ask: "Which colours suit me best?",
    reply: "You are a Warm Autumn. These shades from your palette work best near your face.",
    cards: [],
    swatches: [
      {
        label: "Your colours",
        colours: [
          { name: "Olive", hex: "#5b6b3a" },
          { name: "Terracotta", hex: "#b5603c" },
          { name: "Mustard", hex: "#d9a441" },
          { name: "Rust", hex: "#8a4a2a" },
          { name: "Camel", hex: "#b88a54" },
          { name: "Forest", hex: "#3f5a3a" },
        ],
      },
      {
        label: "Your neutrals",
        colours: [
          { name: "Cream", hex: "#f1e6d0" },
          { name: "Khaki", hex: "#8a6a3f" },
          { name: "Chocolate", hex: "#4a3326" },
        ],
      },
    ],
  },
  {
    id: "perfume",
    chip: "A perfume like mine",
    ask: "Suggest a perfume like my favourites.",
    reply: "You lean woody and warm-spicy. Here are 3 with that character.",
    cards: [
      {
        name: "Amber & Cedar",
        sub: "Example house · EDP",
        art: "bottle-square",
        tint: "#6b4a2b",
        why: ["Woody, like your favourites"],
      },
      {
        name: "Smoked Vetiver",
        sub: "Example house · EDP",
        art: "bottle-tall",
        tint: "#3f4a3a",
        why: ["Earthy and dry", "Suits evening"],
      },
      {
        name: "Cardamom Musk",
        sub: "Example house · EDT",
        art: "bottle-round",
        tint: "#a8845a",
        why: ["Warm-spicy, a note you like"],
      },
    ],
  },
];

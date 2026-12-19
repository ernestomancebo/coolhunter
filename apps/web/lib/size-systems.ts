/**
 * The values the size pickers offer, per gender, from published charts. Each
 * table cites the chart it was copied from; none is computed or converted by
 * us. Switching the shoe scale shows that scale's own published range, never a
 * conversion of the value picked. Non-binary and unset users get the union of
 * the female and male tables. "None" is the UI's, not a table value.
 */
import type { Gender } from "@/lib/profile";
import type { FootwearScale, UiClass } from "@/lib/sizes";

export type { FootwearScale } from "@/lib/sizes";
export type SizeOptions = {
  letters: string[];
  numbers: string[];
  waists: string[];
  lengths: string[];
};

const range = (from: number, to: number, step: number): string[] => {
  const out: string[] = [];
  for (let v = from; v <= to + 1e-9; v += step) out.push(String(Math.round(v * 10) / 10));
  return out;
};

// EN 13402-3 letter codes, the same codes for women (bust girth) and men
// (chest girth): https://en.wikipedia.org/wiki/EN_13402 ("Letter codes" table,
// XXS to 5XL). Spelled so the API's classify_size reads each as a letter.
const LETTERS = ["XXS", "XS", "S", "M", "L", "XL", "XXL", "3XL", "4XL", "5XL"];

// Women's misses sizes, ASTM D5585-11e1 (00 to 20), as tabulated at
// https://en.wikipedia.org/wiki/US_standard_clothing_size. US numbering, used
// for tops, outerwear and bottoms.
const FEMALE_NUMBERS = ["00", ...range(0, 20, 2)];

// Men's suit, jacket and overcoat sizes, EU column (40 to 64), from the
// "Men's suits, suit jackets, blazers, overcoats" row at
// https://en.wikipedia.org/wiki/Clothing_sizes. EU numbering.
const MALE_TOP_NUMBERS = range(40, 64, 2);

// Men's trousers, "Europe, Germany, France, Italy" row (40 to 58) of Levi's
// men's bottoms chart: https://levi.com.ph/pages/mens-bottom-size-chart.
// EU numbering.
const MALE_BOTTOM_NUMBERS = range(40, 58, 2);

// Men's waist in inches, Levi's men's bottoms chart (every inch 28 to 36, then
// 38, 40, 42, 44): https://levi.com.ph/pages/mens-bottom-size-chart; Target's
// Levi's chart lists the same sizes to 42:
// https://digitalcontent.target.com/itemcontent/sizecharts/htmlfragments/men-bottoms/levis/jeans-shorts.html
const MALE_WAISTS = [...range(28, 36, 1), "38", "40", "42", "44"];
// Men's inseam in inches (28, 30, 32, 34), same Levi's chart.
const MALE_LENGTHS = range(28, 34, 2);

// Women's jeans waist (24 to 34) and inseam (28, 30, 32) in inches, Levi's
// product size guide: https://help.levi.com/hc/en-us/articles/360025097092-Levi-s-Product-Size-Guide
const FEMALE_WAISTS = range(24, 34, 2);
const FEMALE_LENGTHS = range(28, 32, 2);

// Shoes, adidas's adult chart as published by evo:
// https://www.evo.com/adidas-shoe-size-chart. US and UK in half sizes as
// listed: men US 4 to 15 and UK 3.5 to 14.5; women US 5 to 13 and the UK
// sizes on the same rows, 3.5 to 11.5. adidas lists EU in thirds (36, 36 2/3,
// 37 1/3 ...); the EU tables keep the chart's range (men 36 to 50, women 36 to
// 46) in whole Paris-point sizes, the step most EU retailers sell
// (https://en.wikipedia.org/wiki/Shoe_size, "Paris point"). The whole-size
// step is our simplification: needs review.
const FOOTWEAR: Record<"female" | "male", Record<FootwearScale, string[]>> = {
  female: { US: range(5, 13, 0.5), UK: range(3.5, 11.5, 0.5), EU: range(36, 46, 1) },
  male: { US: range(4, 15, 0.5), UK: range(3.5, 14.5, 0.5), EU: range(36, 50, 1) },
};

type Sex = "female" | "male";
type Notation = keyof SizeOptions;

const CLOTHING: Record<Sex, Record<Exclude<UiClass, "feet">, SizeOptions>> = {
  female: {
    outer: { letters: LETTERS, numbers: FEMALE_NUMBERS, waists: [], lengths: [] },
    top: { letters: LETTERS, numbers: FEMALE_NUMBERS, waists: [], lengths: [] },
    bottom: {
      letters: LETTERS,
      numbers: FEMALE_NUMBERS,
      waists: FEMALE_WAISTS,
      lengths: FEMALE_LENGTHS,
    },
  },
  male: {
    outer: { letters: LETTERS, numbers: MALE_TOP_NUMBERS, waists: [], lengths: [] },
    top: { letters: LETTERS, numbers: MALE_TOP_NUMBERS, waists: [], lengths: [] },
    bottom: {
      letters: LETTERS,
      numbers: MALE_BOTTOM_NUMBERS,
      waists: MALE_WAISTS,
      lengths: MALE_LENGTHS,
    },
  },
};

/** Every published table by name, for tests and review. */
export const SIZE_TABLES: Readonly<Record<string, readonly string[]>> = {
  letters: LETTERS,
  "female.numbers": FEMALE_NUMBERS,
  "male.top.numbers": MALE_TOP_NUMBERS,
  "male.bottom.numbers": MALE_BOTTOM_NUMBERS,
  "female.waists": FEMALE_WAISTS,
  "female.lengths": FEMALE_LENGTHS,
  "male.waists": MALE_WAISTS,
  "male.lengths": MALE_LENGTHS,
};
export const FOOTWEAR_TABLES: Readonly<Record<string, readonly string[]>> = Object.fromEntries(
  (["female", "male"] as const).flatMap((sex) =>
    (["EU", "US", "UK"] as const).map((scale) => [`${sex}.${scale}`, FOOTWEAR[sex][scale]]),
  ),
);

/** A sort key: letters by EN 13402 order, "00" before "0", numbers by value. */
export function sizeKey(value: string): number {
  const letter = LETTERS.indexOf(value);
  if (letter >= 0) return letter;
  if (value === "00") return -1;
  return Number(value);
}

const union = (lists: readonly (readonly string[])[]): string[] =>
  [...new Set(lists.flat())].sort((a, b) => sizeKey(a) - sizeKey(b));

const sexes = (gender: Gender | null): Sex[] =>
  gender === "female" || gender === "male" ? [gender] : ["female", "male"];

const NONE: SizeOptions = { letters: [], numbers: [], waists: [], lengths: [] };

/** The clothing sizes a class's pickers offer; Feet has none (see footwearOptions). */
export function sizeOptions(gender: Gender | null, cls: UiClass): SizeOptions {
  if (cls === "feet") return { ...NONE };
  const tables = sexes(gender).map((sex) => CLOTHING[sex][cls]);
  const of = (key: Notation) => union(tables.map((t) => t[key]));
  return {
    letters: of("letters"),
    numbers: of("numbers"),
    waists: of("waists"),
    lengths: of("lengths"),
  };
}

/** The shoe sizes published for a scale. */
export function footwearOptions(gender: Gender | null, scale: FootwearScale): string[] {
  return union(sexes(gender).map((sex) => FOOTWEAR[sex][scale]));
}

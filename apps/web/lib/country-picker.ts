/** The country and currency lists as the picker shows them: sorted, filtered, with the usual currency on a pick. */
import { COUNTRIES, CURRENCIES, usualCurrency, type Country, type Currency } from "./countries";

const SORTED: readonly Country[] = [...COUNTRIES].sort((a, b) => a.name.localeCompare(b.name));

/** The countries by name, locale-aware (the source list is in CLDR order). */
export const sortedCountries = (): readonly Country[] => SORTED;

/** Lower case with accents removed, so "aland" finds "Åland". */
const fold = (text: string) =>
  text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();

/** Names people type that the display name does not contain. */
const ALIASES: Record<string, string> = {
  US: "usa america",
  GB: "uk great britain england scotland wales",
};

export function filterCountries(query: string): readonly Country[] {
  const q = fold(query.trim());
  if (q === "") return SORTED;
  return SORTED.filter(
    (c) =>
      fold(c.name).includes(q) ||
      c.code.toLowerCase() === q ||
      (ALIASES[c.code] ?? "").split(" ").some((word) => word.startsWith(q)),
  );
}

export function filterCurrencies(query: string): readonly Currency[] {
  const q = fold(query.trim());
  if (q === "") return CURRENCIES;
  return CURRENCIES.filter((c) =>
    [c.code, c.name, c.symbol].some((field) => fold(field).includes(q)),
  );
}

/** Picking a country selects its usual currency; with none known the current one stays. */
export function pickCountry(
  code: string,
  currency: string | null,
): { country: string; currency: string | null } {
  return { country: code, currency: usualCurrency(code) ?? currency };
}

/** The active option after an arrow key: clamped to the list, starting from none (-1). */
export function nextIndex(index: number, step: 1 | -1, length: number): number {
  if (length === 0) return -1;
  return Math.min(length - 1, Math.max(0, index + step));
}

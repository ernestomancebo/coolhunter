import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CountryCurrency } from "@/components/profile/country-currency";
import { CURRENCIES } from "@/lib/countries";
import {
  filterCountries,
  filterCurrencies,
  nextIndex,
  pickCountry,
  sortedCountries,
} from "@/lib/country-picker";

const render = (country: string | null = null, currency: string | null = null) =>
  renderToStaticMarkup(createElement(CountryCurrency, { country, currency, onChange: () => {} }));

describe("country names people look for", () => {
  it("lists the United States and the United Kingdom under their full names", () => {
    const names = sortedCountries().map((c) => c.name);
    expect(names).toContain("United States");
    expect(names).toContain("United Kingdom");
    expect(names).not.toContain("US");
    expect(names).not.toContain("UK");
  });

  it("finds them by full name, by abbreviation and by the usual nicknames", () => {
    for (const query of ["united states", "states", "us", "usa", "america"])
      expect(filterCountries(query).map((c) => c.code)).toContain("US");
    for (const query of ["united kingdom", "uk", "gb", "britain", "england"])
      expect(filterCountries(query).map((c) => c.code)).toContain("GB");
  });

  it("does not match the short codes inside unrelated names", () => {
    expect(filterCountries("usa").map((c) => c.code)).not.toContain("AU");
  });

  it("uses the full name for Bosnia and Herzegovina", () => {
    expect(sortedCountries().find((c) => c.code === "BA")?.name).toBe("Bosnia and Herzegovina");
  });
});

describe("country picker data", () => {
  it("sorts the countries by name, locale-aware", () => {
    const names = sortedCountries().map((c) => c.name);
    expect(names).toEqual([...names].sort((a, b) => a.localeCompare(b)));
    expect(names.indexOf("Åland Islands")).toBeLessThan(names.indexOf("Albania"));
  });

  it("filters countries by what is typed, ignoring case and accents", () => {
    expect(filterCountries("germ").map((c) => c.code)).toEqual(["DE"]);
    expect(filterCountries("ALAND").map((c) => c.code)).toContain("AX");
    expect(filterCountries("")).toHaveLength(sortedCountries().length);
    expect(filterCountries("zzzz")).toEqual([]);
  });

  it("filters currencies by code, name or symbol", () => {
    expect(filterCurrencies("eur").map((c) => c.code)).toContain("EUR");
    expect(filterCurrencies("dirham").length).toBeGreaterThan(0);
    expect(filterCurrencies("")).toHaveLength(CURRENCIES.length);
  });

  it("picking Germany selects EUR and leaves the currency editable", () => {
    expect(pickCountry("DE", null)).toEqual({ country: "DE", currency: "EUR" });
    expect(pickCountry("DE", "USD")).toEqual({ country: "DE", currency: "EUR" });
  });

  it("keeps the current currency when a country has no usual one", () => {
    expect(pickCountry("ZZ", "GBP")).toEqual({ country: "ZZ", currency: "GBP" });
  });

  it("moves the active option with the arrows, clamped, from none", () => {
    expect(nextIndex(-1, 1, 5)).toBe(0);
    expect(nextIndex(4, 1, 5)).toBe(4);
    expect(nextIndex(0, -1, 5)).toBe(0);
    expect(nextIndex(2, -1, 5)).toBe(1);
    expect(nextIndex(-1, 1, 0)).toBe(-1);
  });
});

describe("country and currency markup", () => {
  const html = render("DE", "EUR");

  it("renders a combobox with a listbox and options for each list", () => {
    expect(html.match(/role="combobox"/g)).toHaveLength(2);
    expect(html.match(/role="listbox"/g)).toHaveLength(2);
    expect(html).toContain('role="option"');
    expect(html).toContain('aria-expanded="true"');
    expect(html).toContain("aria-activedescendant");
    expect(html).toContain('aria-autocomplete="list"');
  });

  it("marks the picked country and currency selected", () => {
    expect(html).toMatch(/role="option"[^>]*aria-selected="true"[^>]*>(?:(?!<\/li>).)*Germany/);
    expect(html).toMatch(/aria-selected="true"[^>]*>(?:(?!<\/li>).)*EUR/);
  });

  it("shows flags only as decorative images", () => {
    expect(html).toContain('<img src="/flags/de.svg" alt=""');
    expect(html).not.toMatch(/<svg/);
  });

  it("shows the currency code beside its symbol", () => {
    expect(html).toMatch(/EUR[^<]*<\/span>[^<]*<span[^>]*>€/);
  });

  it("lists countries in sorted order", () => {
    expect(html.indexOf("Albania")).toBeLessThan(html.indexOf("Germany"));
    expect(html.indexOf("Åland Islands")).toBeLessThan(html.indexOf("Albania"));
  });

  it("has two labelled filters and no emoji or the word ship", () => {
    expect(html).toContain("Country");
    expect(html).toContain("Currency");
    expect(html).not.toMatch(/\p{Extended_Pictographic}/u);
    expect(html.toLowerCase()).not.toContain("ship");
  });
});

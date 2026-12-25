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
  const renderOpen = (initialOpen: "country" | "currency" | null) =>
    renderToStaticMarkup(
      createElement(CountryCurrency, {
        country: "DE",
        currency: "EUR",
        onChange: () => {},
        initialOpen,
      }),
    );

  it("starts closed: the country as a field, the currency as a line with a Change link", () => {
    const html = render("DE", "EUR");
    expect(html).not.toContain('role="listbox"');
    expect(html).not.toContain('role="combobox"');
    expect(html).toContain("Germany");
    expect(html).toMatch(/EUR €/);
    expect(html).toMatch(/aria-expanded="false"[^>]*>Change</);
    expect(html).toMatch(/aria-haspopup="listbox"[^>]*aria-expanded="false"/);
  });

  it("offers Choose instead of Change, and a placeholder, while nothing is set", () => {
    const html = render();
    expect(html).toContain("Choose a country");
    expect(html).toContain("Not set");
    expect(html).toMatch(/>Choose</);
  });

  it("opens one searchable list at a time", () => {
    const country = renderOpen("country");
    expect(country.match(/role="combobox"/g)).toHaveLength(1);
    expect(country.match(/role="listbox"/g)).toHaveLength(1);
    expect(country).toContain('role="option"');
    expect(country).toContain('aria-autocomplete="list"');
    expect(country).toContain("aria-activedescendant");
    const currency = renderOpen("currency");
    expect(currency.match(/role="listbox"/g)).toHaveLength(1);
    expect(currency).toContain(">Close<");
    expect(currency).toContain('aria-label="Search currencies"');
  });

  it("marks the picked country and currency selected in their list", () => {
    expect(renderOpen("country")).toMatch(
      /role="option"[^>]*aria-selected="true"[^>]*>(?:(?!<\/li>).)*Germany/,
    );
    expect(renderOpen("currency")).toMatch(/aria-selected="true"[^>]*>(?:(?!<\/li>).)*EUR/);
  });

  it("shows flags only as decorative images", () => {
    const html = renderOpen("country");
    expect(html).toContain('<img src="/flags/de.svg" alt=""');
    expect(html).not.toMatch(/<svg[^>]*role="img"/);
  });

  it("shows the currency code beside its symbol in the list", () => {
    expect(renderOpen("currency")).toMatch(/EUR[^<]*<\/span>[^<]*<span[^>]*>€/);
  });

  it("lists countries in sorted order", () => {
    const html = renderOpen("country");
    expect(html.indexOf("<span>Albania</span>")).toBeLessThan(html.indexOf("<span>Germany</span>"));
    expect(html.indexOf("Åland Islands")).toBeLessThan(html.indexOf("Albania"));
  });

  it("has labels and no emoji or the word ship", () => {
    const html = render("DE", "EUR");
    expect(html).toContain("Country");
    expect(html).toContain("Currency");
    expect(html).not.toMatch(/\p{Extended_Pictographic}/u);
    expect(html.toLowerCase()).not.toContain("ship");
  });
});

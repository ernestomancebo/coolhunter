import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { COUNTRIES, CURRENCIES, flagUrl, usualCurrency } from "@/lib/countries";

const PUBLIC = fileURLToPath(new URL("../public", import.meta.url));

describe("COUNTRIES", () => {
  it("every country has a code of two capitals and a name", () => {
    expect(COUNTRIES.length).toBeGreaterThan(240);
    for (const c of COUNTRIES) {
      expect(c.code).toMatch(/^[A-Z]{2}$/);
      expect(c.name.trim()).not.toBe("");
    }
  });

  it("has each code once", () => {
    expect(new Set(COUNTRIES.map((c) => c.code)).size).toBe(COUNTRIES.length);
  });

  it("keeps to officially assigned codes", () => {
    expect(COUNTRIES.map((c) => c.code)).not.toContain("XK");
    expect(COUNTRIES.map((c) => c.code)).not.toContain("UK");
  });
});

describe("CURRENCIES", () => {
  it("every currency has a three-capital code, a name and a symbol", () => {
    for (const c of CURRENCIES) {
      expect(c.code).toMatch(/^[A-Z]{3}$/);
      expect(c.name.trim()).not.toBe("");
      expect(c.symbol.trim()).not.toBe("");
    }
    expect(new Set(CURRENCIES.map((c) => c.code)).size).toBe(CURRENCIES.length);
  });

  it("gives the euro its symbol", () => {
    expect(CURRENCIES.find((c) => c.code === "EUR")?.symbol).toBe("€");
  });
});

describe("names", () => {
  it("have no leading or trailing whitespace", () => {
    for (const { name } of [...COUNTRIES, ...CURRENCIES])
      expect(name, JSON.stringify(name)).toBe(name.trim());
  });
});

describe("usualCurrency", () => {
  it("is the euro for Germany", () => {
    expect(usualCurrency("DE")).toBe("EUR");
  });

  it("reads a lower-case code", () => {
    expect(usualCurrency("us")).toBe("USD");
  });

  it("maps every country to a listed currency", () => {
    const codes = new Set(CURRENCIES.map((c) => c.code));
    for (const c of COUNTRIES) expect(codes.has(usualCurrency(c.code) ?? "")).toBe(true);
  });

  it("is undefined for an unknown country", () => {
    expect(usualCurrency("ZZ")).toBeUndefined();
  });
});

describe("flagUrl", () => {
  it("points at the self-hosted flag", () => {
    expect(flagUrl("DE")).toBe("/flags/de.svg");
  });

  it("has a committed flag for every country", () => {
    for (const c of COUNTRIES) expect(existsSync(`${PUBLIC}${flagUrl(c.code)}`)).toBe(true);
  });
});

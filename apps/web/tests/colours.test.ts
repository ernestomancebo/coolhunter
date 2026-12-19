import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { FALLBACK, SWATCHES, swatch } from "@/lib/colours";

// The API's palettes, found from this file so the test runs from any directory.
const PROFILE_PY = fileURLToPath(
  new URL("../../../packages/api/src/coolhunter_api/domain/profile.py", import.meta.url),
);

/**
 * The colour words of one module-level mapping in profile.py, such as
 * `PALETTES: Mapping[...] = MappingProxyType({ ... })`: the text from the line
 * that starts with `NAME:` to the first line that is only `)`, and every
 * double-quoted string in it. The mappings hold nothing else in quotes.
 */
function wordsOf(source: string, name: string): string[] {
  const start = source.indexOf(`\n${name}:`);
  if (start < 0) throw new Error(`${name} not found in profile.py`);
  const end = source.indexOf("\n)", start);
  return [...source.slice(start, end).matchAll(/"([^"]+)"/g)].map((m) => m[1] ?? "");
}

const NEW_NEUTRALS: Record<string, string> = {
  "soft tan": "#d8bfa3",
  "warm beige": "#d8c09a",
  "warm gray": "#9a948c",
  "light taupe": "#c7b8ac",
  "rose beige": "#e0cdc4",
  "cool taupe": "#a99c93",
  greige: "#b7ab9c",
  "warm navy": "#2e3a46",
  espresso: "#3a2318",
  "deep olive": "#3e4322",
  "warm charcoal": "#33302b",
  "cool gray": "#9aa3ad",
  "icy gray": "#dfe3e8",
};

describe("swatch", () => {
  it("resolves every new neutral word to its hex", () => {
    for (const [word, hex] of Object.entries(NEW_NEUTRALS)) expect(swatch(word)).toBe(hex);
  });

  it("reads names regardless of case and spaces", () => {
    expect(swatch("  Icy Gray ")).toBe("#dfe3e8");
  });

  it("falls back to a neutral gray for an unknown name", () => {
    expect(swatch("no such colour")).toBe(FALLBACK);
    expect(FALLBACK).toBe("#9ca3af");
  });

  it("keeps every swatch a six-digit hex", () => {
    for (const hex of Object.values(SWATCHES)) expect(hex).toMatch(/^#[0-9a-f]{6}$/);
  });

  it("has a swatch for every palette and neutral word the API uses", () => {
    const source = readFileSync(PROFILE_PY, "utf8");
    const words = new Set([...wordsOf(source, "PALETTES"), ...wordsOf(source, "NEUTRALS")]);
    expect(words.size).toBeGreaterThan(50);
    const missing = [...words].filter((word) => swatch(word) === FALLBACK);
    expect(missing, `no swatch for: ${missing.join(", ")}`).toEqual([]);
  });
});

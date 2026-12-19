import { describe, expect, it } from "vitest";
import { SWATCHES, swatch } from "@/lib/colours";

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
    expect(swatch("no such colour")).toBe("#9ca3af");
  });

  it("keeps every swatch a six-digit hex", () => {
    for (const hex of Object.values(SWATCHES)) expect(hex).toMatch(/^#[0-9a-f]{6}$/);
  });
});

import { expect, it, vi } from "vitest";
import {
  fragranceQuizApi,
  parseFragranceProfile,
  parseFragrancePreview,
  parseFragranceDefinition,
  normalizeFragranceName,
} from "@/lib/fragrance-quiz";
import { parseProfile } from "@/lib/profile";
import { profile } from "./profile-fixture";
import { answers, definition, perfume, result } from "./fragrance-quiz-fixture";

it("parses provider nulls and rejects incorrect field types", () => {
  expect(parseFragranceProfile(perfume)).toEqual(perfume);
  expect(() => parseFragranceProfile({ ...perfume, projection: "strong" })).toThrow();
  expect(() => parseFragrancePreview({ ...result, availability: "wrong" })).toThrow();
  expect(parseFragranceDefinition(definition)).toEqual(definition);
});
it("accepts older profile responses and saved preferences", () => {
  const old: Partial<ReturnType<typeof profile>> = profile();
  delete old.fragrance;
  expect(parseProfile(old).fragrance).toBeNull();
  const fragrance = { version: 1, confirmed_at: "2026-12-19", preferences: result.preferences };
  expect(parseProfile({ ...old, fragrance }).fragrance).toEqual(fragrance);
});
it("encodes search term and sends versioned answers", async () => {
  const f = vi.fn(async () => new Response(JSON.stringify([perfume])));
  await fragranceQuizApi.searchFavorites("A & B", f);
  expect(f).toHaveBeenCalledWith(
    "/api/profile/fragrance-quiz/favorites?q=A%20%26%20B",
    expect.objectContaining({ method: "GET" }),
  );
  const preview = vi.fn(async () => new Response(JSON.stringify(result)));
  expect(await fragranceQuizApi.preview(answers, preview)).toEqual(result);
  expect(preview).toHaveBeenCalledWith(
    "/api/profile/fragrance-quiz/preview",
    expect.objectContaining({ method: "POST", body: JSON.stringify(answers) }),
  );
});

it("sends a DELETE scoped to fragrance and propagates failure", async () => {
  const f = vi.fn(async () => new Response(null, { status: 204 }));
  await fragranceQuizApi.clear(f);
  expect(f).toHaveBeenCalledWith(
    "/api/profile/fragrance-quiz",
    expect.objectContaining({ method: "DELETE" }),
  );
  await expect(
    fragranceQuizApi.clear(async () => new Response(null, { status: 502 })),
  ).rejects.toThrow();
});
it("normalises favourite names like the server", () => {
  expect(normalizeFragranceName("Terre d'Hermès")).toBe(normalizeFragranceName("terre d'hermes  "));
  expect(normalizeFragranceName("  Bleu   de CHANEL ")).toBe("bleu de chanel");
});

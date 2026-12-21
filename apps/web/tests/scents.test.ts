import { describe, expect, it, vi } from "vitest";
import { ProblemError, parseProfile } from "@/lib/profile";
import {
  clearFragrance,
  parseScents,
  removeScent,
  scentsApi,
  withoutNote,
  type ScentsView,
} from "@/lib/scents";
import { profile } from "./profile-fixture";

const view: ScentsView = {
  liked: [
    { note: "oud", scent_class: "woods", guessed: false },
    { note: "tuberose", scent_class: "floral", guessed: true },
  ],
  avoided: [{ note: "patchouli", scent_class: null, guessed: false }],
  confirmed_at: "2026-12-22T00:00:00Z",
};

describe("parseScents", () => {
  it("reads null, a note with and without a class, and refuses malformed shapes", () => {
    expect(parseScents(null)).toBeNull();
    expect(parseScents(view)).toEqual(view);
    expect(() => parseScents({ ...view, liked: [{ note: "oud" }] })).toThrow();
    expect(() => parseScents({ ...view, liked: "oud" })).toThrow();
    expect(() => parseScents({ ...view, confirmed_at: 3 })).toThrow();
    expect(() =>
      parseScents({ ...view, avoided: [{ note: "x", scent_class: 4, guessed: false }] }),
    ).toThrow();
  });

  it("is read by parseProfile, and an older response without scents reads as none", () => {
    const old: Partial<ReturnType<typeof profile>> = profile();
    delete old.scents;
    expect(parseProfile(old).scents).toBeNull();
    expect(parseProfile({ ...old, scents: view }).scents).toEqual(view);
  });
});

describe("scentsApi", () => {
  it("replaces both lists through the proxy and reads the answer", async () => {
    const f = vi.fn(async () => new Response(JSON.stringify(view)));
    expect(await scentsApi.replace(view.liked, view.avoided, f)).toEqual(view);
    expect(f).toHaveBeenCalledWith(
      "/api/profile/scents",
      expect.objectContaining({
        method: "PUT",
        body: JSON.stringify({ liked: view.liked, avoided: view.avoided }),
      }),
    );
  });

  it("reads null when empty lists clear the fact", async () => {
    const f = vi.fn(async () => new Response("null"));
    expect(await scentsApi.replace([], [], f)).toBeNull();
  });

  it("clears with a DELETE and propagates failure", async () => {
    const f = vi.fn(async () => new Response(null, { status: 204 }));
    await scentsApi.clear(f);
    expect(f).toHaveBeenCalledWith(
      "/api/profile/scents",
      expect.objectContaining({ method: "DELETE" }),
    );
    await expect(
      scentsApi.clear(async () => new Response(null, { status: 502 })),
    ).rejects.toThrow();
  });
});

describe("removing a note", () => {
  it("keeps the remaining notes unchanged, class and guess included", () => {
    expect(withoutNote(view, "liked", "oud")).toEqual({
      liked: [view.liked[1]],
      avoided: view.avoided,
    });
    expect(withoutNote(view, "avoided", "patchouli")).toEqual({ liked: view.liked, avoided: [] });
  });

  it("sends the remaining notes then refreshes", async () => {
    const replace = vi.fn(async () => view);
    const refresh = vi.fn(async () => {});
    expect(await removeScent(view, "liked", "oud", { replace, refresh })).toBe("removed");
    expect(replace).toHaveBeenCalledWith([view.liked[1]], view.avoided);
    expect(refresh).toHaveBeenCalledOnce();
  });

  it("sends empty lists for the last note", async () => {
    const last: ScentsView = { ...view, liked: [], avoided: view.avoided.slice(0, 1) };
    const replace = vi.fn(async () => null);
    await removeScent(last, "avoided", "patchouli", { replace, refresh: async () => {} });
    expect(replace).toHaveBeenCalledWith([], []);
  });

  it("refreshes quietly when a quiz appeared meanwhile (409)", async () => {
    const refresh = vi.fn(async () => {});
    const replace = vi.fn(async () => {
      throw new ProblemError("scents-conflict", 409);
    });
    expect(await removeScent(view, "liked", "oud", { replace, refresh })).toBe("conflict");
    expect(refresh).toHaveBeenCalledOnce();
  });

  it("reports any other failure without refreshing", async () => {
    const refresh = vi.fn(async () => {});
    const replace = vi.fn(async () => {
      throw new ProblemError("boom", 500);
    });
    expect(await removeScent(view, "liked", "oud", { replace, refresh })).toBe("failed");
    expect(refresh).not.toHaveBeenCalled();
  });
});

describe("clearing the fragrance", () => {
  it("clears the quiz and the stated scents", async () => {
    const f = vi.fn(async () => new Response(null, { status: 204 }));
    await clearFragrance(f);
    expect(f).toHaveBeenCalledWith(
      "/api/profile/fragrance-quiz",
      expect.objectContaining({ method: "DELETE" }),
    );
    expect(f).toHaveBeenCalledWith(
      "/api/profile/scents",
      expect.objectContaining({ method: "DELETE" }),
    );
  });
});

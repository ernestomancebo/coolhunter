import { describe, expect, it, vi } from "vitest";
import { fetchFragranceDetails, parseFragrancesPart } from "@/lib/fragrances";

const item = (n: number, extra: Record<string, unknown> = {}) => ({
  id: `f${n}`,
  house: ` House ${n} `,
  name: `Name ${n}`,
  concentration: "EDP",
  reasons: ["Fresh"],
  status: "found",
  ...extra,
});

const part = (over: Record<string, unknown> = {}) => ({
  v: 1,
  kind: "results",
  search_id: "s1",
  title: " Fragrance picks ",
  items: [item(1), item(2)],
  taste_used: ["citrus"],
  generic: false,
  relaxed: true,
  nothing_matched: false,
  ...over,
});

describe("parseFragrancesPart", () => {
  it("reads a results part and trims strings", () => {
    const parsed = parseFragrancesPart(part());
    expect(parsed).toMatchObject({
      kind: "results",
      searchId: "s1",
      title: "Fragrance picks",
      tasteUsed: ["citrus"],
      generic: false,
      relaxed: true,
      nothingMatched: false,
    });
    expect(parsed?.items[0]).toEqual({
      id: "f1",
      house: "House 1",
      name: "Name 1",
      concentration: "EDP",
      reasons: ["Fresh"],
      status: "found",
      conflicts: [],
    });
  });

  it("reads a compare part with conflicts and an assumed concentration", () => {
    const parsed = parseFragrancesPart(
      part({
        kind: "compare",
        items: [
          item(1, { status: "assumed_concentration", conflicts: ["Not the same"] }),
          item(2, { concentration: null }),
        ],
      }),
    );
    expect(parsed?.kind).toBe("compare");
    expect(parsed?.items[0]).toMatchObject({
      status: "assumed_concentration",
      conflicts: ["Not the same"],
    });
    expect(parsed?.items[1]?.concentration).toBeNull();
  });

  it("ignores anything it cannot read", () => {
    expect(parseFragrancesPart(part({ v: 2 }))).toBeNull();
    expect(parseFragrancesPart(part({ kind: "other" }))).toBeNull();
    expect(parseFragrancesPart(part({ search_id: undefined }))).toBeNull();
    expect(parseFragrancesPart(part({ items: "x" }))).toBeNull();
    expect(parseFragrancesPart(part({ items: [{ id: 3 }, null] }))).toBeNull();
    expect(parseFragrancesPart(null)).toBeNull();
    expect(parseFragrancesPart("x")).toBeNull();
  });

  it("skips an unreadable item among good ones", () => {
    const parsed = parseFragrancesPart(part({ items: [item(1), { id: "" }, item(3)] }));
    expect(parsed?.items.map((i) => i.id)).toEqual(["f1", "f3"]);
  });

  it("caps results at 6 and compare at 3", () => {
    const many = Array.from({ length: 9 }, (_, i) => item(i));
    expect(parseFragrancesPart(part({ items: many }))?.items).toHaveLength(6);
    expect(parseFragrancesPart(part({ kind: "compare", items: many }))?.items).toHaveLength(3);
  });
});

describe("fetchFragranceDetails", () => {
  const signal = new AbortController().signal;
  const reply = (status: number, body: unknown) =>
    vi.fn(async () => new Response(JSON.stringify(body), { status }));

  it("reads details and drops a link that is not https on 10ml.com", async () => {
    vi.stubGlobal(
      "fetch",
      reply(200, {
        fragrances: [
          {
            id: "a",
            notes: ["rose"],
            accords: ["floral"],
            projection_label: "Moderate",
            year: 2020,
            audience: "women",
            url: "https://10ml.com/p/a",
          },
          { id: "b", notes: [], accords: [], url: "https://evil.example/p" },
          { id: "c", notes: [], accords: [], url: "http://10ml.com/p" },
        ],
      }),
    );
    const details = await fetchFragranceDetails(["a", "b", "c"], signal);
    expect(details?.[0]).toEqual({
      id: "a",
      notes: ["rose"],
      accords: ["floral"],
      projectionLabel: "Moderate",
      year: 2020,
      audience: "women",
      url: "https://10ml.com/p/a",
    });
    expect(details?.[1]?.url).toBeNull();
    expect(details?.[2]?.url).toBeNull();
  });

  it("is null on a non-200 and on a thrown error", async () => {
    vi.stubGlobal("fetch", reply(503, {}));
    expect(await fetchFragranceDetails(["a"], signal)).toBeNull();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new Error("down");
      }),
    );
    expect(await fetchFragranceDetails(["a"], signal)).toBeNull();
  });
});

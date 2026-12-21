import { describe, expect, it } from "vitest";
import {
  filterSummary,
  formatPrice,
  MAX_CURSOR,
  parseProductsPart,
  parseSearchPage,
  productsUrl,
  searchPageBody,
  searchPageStateFor,
  searchPagesUrl,
  stateFor,
  toCards,
} from "@/lib/products";

const URL_WITH_GSID = "https://shop.example.com/products/tee?variant=2&_gsid=abc123&utm_source=x";

const PART = {
  query: "linen shirt",
  filters: { country: "ES" },
  cursor: null,
  items: [
    { product_id: "gid://shopify/p/test-1", variant_id: "gid://shopify/v/test-1a" },
    { product_id: "gid://shopify/p/test-2", variant_id: null },
  ],
};

const LOCAL_EUR = new Intl.NumberFormat(undefined, { style: "currency", currency: "EUR" }).format(
  49.9,
);

const FOUND = {
  product_id: "gid://shopify/p/test-1",
  variant_id: "gid://shopify/v/test-1a",
  gone: false,
  title: "Test linen shirt",
  image_url: "https://cdn.example.com/a.jpg",
  price: "49.90",
  currency: "EUR",
  seller: "Test Shop",
  url: URL_WITH_GSID,
  available: true,
  size: "M",
};

describe("parseProductsPart", () => {
  it("reads the items and the country, with defaults for a part stored before references", () => {
    expect(parseProductsPart(PART)).toEqual({
      searchId: null,
      title: "linen shirt",
      query: "linen shirt",
      country: "ES",
      filters: {
        country: "ES",
        maxPrice: null,
        currency: null,
        sizes: [],
        colours: [],
        gender: null,
      },
      cursor: null,
      items: PART.items,
      matches: [
        { reasons: [], unverified: [] },
        { reasons: [], unverified: [] },
      ],
    });
  });

  it("reads the reference identity, title, cursor, filters and match reasons", () => {
    const part = parseProductsPart({
      ...PART,
      search_id: "9f2c",
      search_title: "Linen shirts under 60",
      cursor: "c1",
      filters: {
        country: "ES",
        max_price: "60",
        currency: "EUR",
        sizes: ["M"],
        colours: ["navy"],
        gender: "Female",
      },
      matches: [
        { reasons: ["Suits your palette"], unverified: ["fabric"] },
        { reasons: [], unverified: [] },
      ],
    });
    expect(part).toMatchObject({
      searchId: "9f2c",
      title: "Linen shirts under 60",
      cursor: "c1",
      filters: {
        country: "ES",
        maxPrice: "60",
        currency: "EUR",
        sizes: ["M"],
        colours: ["navy"],
        gender: "Female",
      },
      matches: [
        { reasons: ["Suits your palette"], unverified: ["fabric"] },
        { reasons: [], unverified: [] },
      ],
    });
  });

  it("keeps the longest search id the API takes, a legacy `<message id>.<n>` included", () => {
    const legacy = `${"m".repeat(200)}.123`;
    expect(parseProductsPart({ ...PART, search_id: legacy })!.searchId).toBe(legacy);
    expect(parseProductsPart({ ...PART, search_id: `${"m".repeat(201)}` })!.searchId).toBeNull();
    expect(parseProductsPart({ ...PART, search_id: "a/b" })!.searchId).toBeNull();
  });

  it("keeps an empty search, so the chat can point at its empty state", () => {
    const part = parseProductsPart({ ...PART, items: [], search_id: "e1", cursor: "c" });
    expect(part).toMatchObject({ searchId: "e1", items: [], matches: [], cursor: "c" });
  });

  it("drops misaligned matches and unreadable optional fields instead of the part", () => {
    const part = parseProductsPart({
      ...PART,
      search_id: 4,
      search_title: "",
      cursor: 9,
      matches: [{ reasons: ["x"], unverified: [] }],
      filters: { country: "es", max_price: 5, sizes: "M", gender: "Robot" },
    })!;
    expect(part.searchId).toBeNull();
    expect(part.title).toBe("linen shirt");
    expect(part.cursor).toBeNull();
    expect(part.matches).toEqual([
      { reasons: [], unverified: [] },
      { reasons: [], unverified: [] },
    ]);
    expect(part.filters).toEqual({
      country: "ES",
      maxPrice: null,
      currency: null,
      sizes: [],
      colours: [],
      gender: null,
    });
  });

  it("names a search without a query or title plainly", () => {
    expect(parseProductsPart({ filters: { country: "ES" }, items: [] })?.title).toBe(
      "Search results",
    );
  });

  it("keeps at most MAX_IDS refs, matches aligned", () => {
    const many = Array.from({ length: 30 }, (_, n) => ({ product_id: `p${n}`, variant_id: null }));
    const part = parseProductsPart({
      ...PART,
      items: many,
      matches: many.map((_, n) => ({ reasons: [`r${n}`], unverified: [] })),
    })!;
    expect(part.items).toHaveLength(24);
    expect(part.matches).toHaveLength(24);
    expect(part.matches[23]).toEqual({ reasons: ["r23"], unverified: [] });
  });

  it.each([
    ["undefined", undefined],
    ["a string", "x"],
    ["no items", { filters: { country: "ES" } }],
    ["no filters", { ...PART, filters: undefined }],
    ["a bad country", { ...PART, filters: { country: "Spain" } }],
    ["an item without a product id", { ...PART, items: [{ variant_id: "v" }] }],
    ["a non-string variant id", { ...PART, items: [{ product_id: "p", variant_id: 3 }] }],
  ])("is null for %s", (_name, data) => {
    expect(parseProductsPart(data)).toBeNull();
  });
});

describe("filterSummary", () => {
  it("names the applied filters in words", () => {
    expect(
      filterSummary({
        country: "ES",
        maxPrice: "60",
        currency: "EUR",
        sizes: ["M", "L"],
        colours: ["navy"],
        gender: "Female",
      }),
    ).toEqual(["Spain", "Up to 60 EUR", "Sizes M, L", "Colours navy", "Women"]);
    expect(
      filterSummary({
        country: "ZZ",
        maxPrice: null,
        currency: null,
        sizes: [],
        colours: [],
        gender: null,
      }),
    ).toEqual(["ZZ"]);
  });
});

describe("productsUrl", () => {
  it("joins product:variant refs and passes the country", () => {
    const part = parseProductsPart({
      filters: { country: "ES" },
      items: [
        { product_id: "p1", variant_id: "v1" },
        { product_id: "p2", variant_id: null },
      ],
    })!;
    const url = new URL(productsUrl(part), "http://x");
    expect(url.pathname).toBe("/api/products");
    expect(url.searchParams.get("ids")).toBe("p1:v1,p2");
    expect(url.searchParams.get("country")).toBe("ES");
  });
});

describe("toCards", () => {
  const part = parseProductsPart(PART)!;

  it("maps by position and keeps the shop url untouched", () => {
    const cards = toCards(part.items, {
      products: [
        FOUND,
        { ...FOUND, product_id: "p2", variant_id: "resolved-first", title: "Second" },
      ],
    });
    expect(cards).toHaveLength(2);
    expect(cards![0]).toMatchObject({
      kind: "card",
      title: "Test linen shirt",
      price: LOCAL_EUR,
      seller: "Test Shop",
      size: "M",
      url: URL_WITH_GSID,
    });
    expect(cards![1]).toMatchObject({ kind: "card", title: "Second" });
  });

  it("lines up by index even when the response ids differ from the request", () => {
    const cards = toCards(part.items, {
      products: [
        {
          ...FOUND,
          product_id: "gid://shopify/p/test-2",
          variant_id: "other",
          title: "First slot",
        },
        {
          ...FOUND,
          product_id: "gid://shopify/p/test-1",
          variant_id: "gid://shopify/v/test-1a",
          title: "Second slot",
        },
      ],
    });
    expect(cards!.map((c) => (c.kind === "card" ? c.title : null))).toEqual([
      "First slot",
      "Second slot",
    ]);
  });

  it("marks gone items", () => {
    const cards = toCards(part.items, {
      products: [FOUND, { product_id: "p2", variant_id: "x", gone: true }],
    });
    expect(cards![1]).toEqual({ kind: "gone" });
  });

  it("treats an entry without a title or a usable url as gone", () => {
    const cards = toCards(part.items, {
      products: [
        { ...FOUND, title: undefined },
        { ...FOUND, url: "javascript:alert(1)" },
      ],
    });
    expect(cards).toEqual([{ kind: "gone" }, { kind: "gone" }]);
  });

  it("is null for a response that does not match the request", () => {
    expect(toCards(part.items, { products: [FOUND] })).toBeNull();
    expect(toCards(part.items, { nope: 1 })).toBeNull();
    expect(toCards(part.items, null)).toBeNull();
  });
});

describe("formatPrice", () => {
  it("formats in the currency with its own decimals", () => {
    expect(formatPrice("29.90", "USD", "en-US")).toBe("$29.90");
    expect(formatPrice("5000", "JPY", "en-US")).toBe("¥5,000");
    expect(formatPrice("49.90", "EUR")).toBe(LOCAL_EUR);
  });
  it("falls back to the price and its code for a currency Intl does not take", () => {
    expect(formatPrice("49.90", "not-a-currency")).toBe("49.90 not-a-currency");
  });
  it("falls back for a price that is not a number", () => {
    expect(formatPrice("about 50", "EUR")).toBe("about 50 EUR");
  });
  it("is the bare price without a currency", () => {
    expect(formatPrice("49.90", null)).toBe("49.90");
  });
});

describe("stateFor", () => {
  const part = parseProductsPart(PART)!;
  const body = { products: [FOUND, FOUND] };

  it("is ready for a matching 200", () => {
    expect(stateFor(200, body, part.items)).toMatchObject({ status: "ready" });
  });
  it("is busy for 503", () => {
    expect(stateFor(503, null, part.items)).toEqual({ status: "error", reason: "busy" });
  });
  it("is unavailable for 404: the catalog is off", () => {
    expect(stateFor(404, null, part.items)).toEqual({ status: "error", reason: "unavailable" });
  });
  it.each([422, 500, 502])("is a plain failure for %s", (status) => {
    expect(stateFor(status, null, part.items)).toEqual({ status: "error", reason: "failed" });
  });
  it("is a plain failure for a 200 that does not match", () => {
    expect(stateFor(200, { products: [] }, part.items)).toEqual({
      status: "error",
      reason: "failed",
    });
  });
});

describe("a search's next batch", () => {
  const PAGE = {
    items: [
      { product_id: "gid://shopify/p/test-3", variant_id: "gid://shopify/p/test-3/v1" },
      { product_id: "gid://shopify/p/test-4", variant_id: null },
    ],
    matches: [
      { reasons: ["Leather"], unverified: ["silhouette"] },
      { reasons: [], unverified: [] },
    ],
    next_cursor: "c3",
  };

  it("is asked for at the conversation's search, segments encoded", () => {
    expect(searchPagesUrl("chat-1", "msg_1.2")).toBe(
      "/api/conversations/chat-1/searches/msg_1.2/pages",
    );
    expect(searchPagesUrl("a b", "c/d")).toBe("/api/conversations/a%20b/searches/c%2Fd/pages");
    expect(JSON.parse(searchPageBody("c2"))).toEqual({ cursor: "c2" });
  });

  it("parses refs, matches and the next cursor", () => {
    expect(parseSearchPage(PAGE)).toEqual({
      items: [
        { product_id: "gid://shopify/p/test-3", variant_id: "gid://shopify/p/test-3/v1" },
        { product_id: "gid://shopify/p/test-4", variant_id: null },
      ],
      matches: [
        { reasons: ["Leather"], unverified: ["silhouette"] },
        { reasons: [], unverified: [] },
      ],
      nextCursor: "c3",
    });
    expect(parseSearchPage({ items: [], matches: [], next_cursor: null })).toEqual({
      items: [],
      matches: [],
      nextCursor: null,
    });
  });

  it.each([
    null,
    [],
    { ...PAGE, items: "x" },
    { ...PAGE, matches: PAGE.matches.slice(1) },
    { ...PAGE, matches: [{ reasons: [1], unverified: [] }, PAGE.matches[1]] },
    { ...PAGE, items: [{ product_id: "" }, PAGE.items[1]] },
    { ...PAGE, next_cursor: 7 },
    { ...PAGE, next_cursor: "" },
    { ...PAGE, next_cursor: "x".repeat(MAX_CURSOR + 1) },
    {
      items: Array.from({ length: 25 }, (_, i) => ({ product_id: `p${i}`, variant_id: null })),
      matches: Array.from({ length: 25 }, () => ({ reasons: [], unverified: [] })),
      next_cursor: null,
    },
  ])("refuses a malformed answer %#", (body) => {
    expect(parseSearchPage(body)).toBeNull();
  });

  it("reads each status as the panel's state", () => {
    expect(searchPageStateFor(200, PAGE)).toEqual({
      status: "ready",
      page: parseSearchPage(PAGE),
    });
    expect(searchPageStateFor(200, { items: "x" })).toEqual({ status: "error", reason: "failed" });
    expect(
      searchPageStateFor(409, { type: "stale-page", action: "restart", restart: PAGE }),
    ).toEqual({ status: "stale", restart: parseSearchPage(PAGE) });
    // a stale answer without a usable restart batch is the upstream failing
    for (const restart of [undefined, null, { ...PAGE, matches: [] }, { items: "x" }]) {
      expect(searchPageStateFor(409, { type: "stale-page", action: "restart", restart })).toEqual({
        status: "error",
        reason: "failed",
      });
    }
    expect(searchPageStateFor(409, { type: "other" })).toEqual({
      status: "error",
      reason: "failed",
    });
    expect(searchPageStateFor(503, {})).toEqual({ status: "error", reason: "busy" });
    expect(searchPageStateFor(404, {})).toEqual({ status: "error", reason: "unavailable" });
    expect(searchPageStateFor(502, {})).toEqual({ status: "error", reason: "failed" });
  });
});

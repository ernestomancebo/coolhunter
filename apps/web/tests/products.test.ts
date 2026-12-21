import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ProductCards } from "@/components/data-parts";
import {
  CHAT_CARDS,
  chatCards,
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
  it("reads the items and the country", () => {
    expect(parseProductsPart(PART)).toEqual({ country: "ES", items: PART.items });
  });

  it.each([
    ["undefined", undefined],
    ["a string", "x"],
    ["no items", { filters: { country: "ES" } }],
    ["empty items", { ...PART, items: [] }],
    ["no filters", { ...PART, filters: undefined }],
    ["a bad country", { ...PART, filters: { country: "Spain" } }],
    ["an item without a product id", { ...PART, items: [{ variant_id: "v" }] }],
    ["a non-string variant id", { ...PART, items: [{ product_id: "p", variant_id: 3 }] }],
  ])("is null for %s", (_name, data) => {
    expect(parseProductsPart(data)).toBeNull();
  });
});

describe("chatCards", () => {
  const many = {
    ...PART,
    items: Array.from({ length: 24 }, (_, n) => ({
      product_id: `gid://shopify/p/test-${n}`,
      variant_id: null,
    })),
  };

  it("keeps every ref in the part but renders only the first six in chat", () => {
    const part = parseProductsPart(many)!;
    expect(part.items).toHaveLength(24);
    expect(CHAT_CARDS).toBe(6);
    const shown = chatCards(part);
    expect(shown.items).toEqual(many.items.slice(0, 6));
    expect(shown.country).toBe("ES");
    expect(productsUrl(shown)).toContain("test-5");
    expect(productsUrl(shown)).not.toContain("test-6");
  });

  it("leaves a short part as it is", () => {
    const part = parseProductsPart(PART)!;
    expect(chatCards(part)).toEqual(part);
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

describe("ProductCards", () => {
  const part = parseProductsPart(PART)!;
  const render = (state: Parameters<typeof ProductCards>[0]["state"]) =>
    renderToStaticMarkup(createElement(ProductCards, { state }));

  it("links to the shop url exactly, _gsid included", () => {
    const cards = toCards(part.items, { products: [FOUND, { ...FOUND, title: "Other" }] })!;
    const html = render({ status: "ready", cards });
    const hrefs = [...html.matchAll(/href="([^"]*)"/g)].map((m) => m[1]!.replaceAll("&amp;", "&"));
    expect(hrefs).toContain(URL_WITH_GSID);
    expect(html).toContain('target="_blank"');
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain("Open in shop");
    expect(html).toContain('alt="Test linen shirt"');
    expect(html).toContain('loading="lazy"');
    expect(html).toContain(LOCAL_EUR);
    expect(html).toContain("Test Shop");
  });

  it("gives a gone item no link", () => {
    const html = render({ status: "ready", cards: [{ kind: "gone" }] });
    expect(html).toContain("No longer available");
    expect(html).not.toContain("<a");
  });

  it("says so when the cards cannot load", () => {
    expect(render({ status: "error", reason: "failed" })).toContain(
      "Couldn&#x27;t load these items. Try again shortly.",
    );
    expect(render({ status: "error", reason: "busy" })).toContain(
      "Search providers are busy, try again in a moment.",
    );
  });

  it("says the items are gone, without asking to try again, when the catalog is off", () => {
    const html = render({ status: "error", reason: "unavailable" });
    expect(html).toContain("These items aren&#x27;t available any more.");
    expect(html.toLowerCase()).not.toContain("try again");
  });

  it("renders nothing while loading", () => {
    expect(render({ status: "loading" })).toBe("");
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

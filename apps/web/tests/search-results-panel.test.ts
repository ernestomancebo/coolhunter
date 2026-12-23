import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import * as dataParts from "@/components/data-parts";
import { FragrancesReferenceButton, SearchReferenceButton } from "@/components/data-parts";
import { ResultsView } from "@/components/search-results-panel";
import { parseFragrancesPart } from "@/lib/fragrances";
import { type ProductRef, parseProductsPart, toCards } from "@/lib/products";
import type { SearchResultsSnapshot } from "@/lib/search-results-controller";
import { toReference } from "@/lib/search-results-controller";

const URL_WITH_GSID = "https://shop.example.com/products/tee?variant=2&_gsid=abc123&utm_source=x";
const LOCAL_EUR = new Intl.NumberFormat(undefined, { style: "currency", currency: "EUR" }).format(
  49.9,
);

const items: ProductRef[] = Array.from({ length: 6 }, (_, i) => ({
  product_id: `gid://shopify/p/test-${i}`,
  variant_id: null,
}));

const PART = parseProductsPart({
  search_id: "s1",
  search_title: "Linen shirts",
  query: "linen shirt",
  filters: { country: "ES", max_price: "60", currency: "EUR", sizes: ["M"], gender: "Female" },
  cursor: "c1",
  items,
  matches: items.map((_, i) => ({
    reasons: i === 0 ? ["Suits your palette"] : [],
  })),
})!;
const REF = toReference(PART, "conv-1", "msg-1");

const FOUND = {
  title: "Test linen shirt",
  image_url: "https://cdn.example.com/a.jpg",
  price: "49.90",
  currency: "EUR",
  seller: "Test Shop",
  url: URL_WITH_GSID,
  available: true,
  size: "M",
};

const cards = toCards(items, {
  products: items.map((_, i) =>
    i === 5 ? { gone: true } : { ...FOUND, available: i !== 1, title: `Shirt ${i}` },
  ),
})!;

const snapshot = (over: Partial<SearchResultsSnapshot> = {}): SearchResultsSnapshot => ({
  open: true,
  selected: REF,
  page: 1,
  pageRefs: items,
  pageMatches: PART.matches,
  cards: { status: "ready", cards },
  step: { status: "idle", nothingNew: false },
  hasPrevious: false,
  hasNext: true,
  end: null,
  restarted: false,
  loaded: 6,
  ...over,
});

const noop = () => {};
const view = (over: Partial<SearchResultsSnapshot> = {}) =>
  renderToStaticMarkup(
    createElement(ResultsView, {
      snapshot: snapshot(over),
      titleId: "results-title",
      onNext: noop,
      onPrevious: noop,
      onRetry: noop,
      onClose: noop,
    }),
  );

describe("SearchReferenceButton", () => {
  const button = (part = PART) =>
    renderToStaticMarkup(createElement(SearchReferenceButton, { part, onOpen: noop }));

  it("is one button naming the search and how many products it returned", () => {
    const html = button();
    expect(html).toContain('type="button"');
    expect(html).toContain("View results");
    expect(html).toContain("Linen shirts");
    expect(html).toContain("6 products");
  });

  it("puts no product grid, image or shop link in the chat message", () => {
    const html = button();
    expect(html).not.toContain("<ul");
    expect(html).not.toContain("<img");
    expect(html).not.toContain("<a ");
    expect(html).not.toContain("Open in shop");
    expect("ProductCards" in dataParts).toBe(false);
  });

  it("points an empty search at its empty state", () => {
    const html = button({ ...PART, items: [], matches: [] });
    expect(html).toContain("No matches");
    expect(html).toContain("Linen shirts");
  });
});

describe("ResultsView", () => {
  it("titles the panel and names the applied filters", () => {
    const html = view();
    expect(html).toContain('id="results-title"');
    expect(html).toContain("Linen shirts");
    expect(html).toContain('aria-label="Search criteria"');
    expect(html).toContain("Spain");
    expect(html).toContain("Up to 60 EUR");
    expect(html).toContain("Sizes M");
    expect(html).toContain("Women");
  });

  it("shows the page's products in a grid with prices, merchants, availability and shop links unchanged", () => {
    const html = view();
    expect(html).toContain('aria-label="Products"');
    expect(html.match(/<li/g)?.length).toBeGreaterThanOrEqual(6);
    const hrefs = [...html.matchAll(/href="([^"]*)"/g)].map((m) => m[1]!.replaceAll("&amp;", "&"));
    expect(hrefs).toContain(URL_WITH_GSID);
    expect(html).toContain('target="_blank"');
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain(LOCAL_EUR);
    expect(html).toContain("Test Shop");
    expect(html).toContain('alt="Shirt 0"');
    expect(html).toContain("In stock");
    expect(html).toContain("Out of stock");
    expect(html).toContain("No longer available");
  });

  it("shows the evidence behind a match", () => {
    const html = view();
    expect(html).toContain("Suits your palette");
    expect(html).not.toContain("Not verified");
  });

  it("pages with real buttons, the current page and the products loaded, never a total", () => {
    const html = view({ page: 2, hasPrevious: true, loaded: 12 });
    expect(html).toContain('aria-label="Result pages"');
    expect(html).toMatch(/<button[^>]*>Previous<\/button>/);
    expect(html).toMatch(/<button[^>]*>Next<\/button>/);
    expect(html).toContain("Page 2");
    expect(html).toContain("12 products loaded");
    expect(html).not.toMatch(/of \d+/);
  });

  it("disables Previous on page one and Next at the end, and says why it ended", () => {
    const html = view({ hasNext: false, end: "exhausted" });
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Previous<\/button>/);
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Next<\/button>/);
    expect(html).toContain("That&#x27;s everything this search found.");
    expect(view({ hasNext: false, end: "limit" })).toContain("Refine the search in the chat");
  });

  it("has a close button", () => {
    expect(view()).toMatch(/<button[^>]*aria-label="Close results"/);
  });

  it("shows loading placeholders while the cards load", () => {
    const html = view({ cards: { status: "loading" } });
    expect(html).toContain('aria-busy="true"');
    expect(html).toContain("Loading products");
  });

  it("shows the empty state for a search without products", () => {
    const html = view({
      pageRefs: [],
      pageMatches: [],
      cards: { status: "ready", cards: [] },
      hasNext: false,
      end: "exhausted",
      loaded: 0,
    });
    expect(html).toContain("No products matched this search.");
    expect(html).not.toContain('aria-label="Products"');
  });

  it("offers a retry for a failure and a busy catalog, but not for an unavailable one", () => {
    const failed = view({ cards: { status: "error", reason: "failed" } });
    expect(failed).toContain("Couldn&#x27;t load these products.");
    expect(failed).toMatch(/<button[^>]*>Try again<\/button>/);
    const busy = view({ cards: { status: "error", reason: "busy" } });
    expect(busy).toContain("Search providers are busy");
    expect(busy).toMatch(/<button[^>]*>Try again<\/button>/);
    const gone = view({ cards: { status: "error", reason: "unavailable" } });
    expect(gone).toContain("These products aren&#x27;t available any more.");
    expect(gone).not.toContain("Try again");
  });

  it("says when the next batch is loading, failed, held nothing new, or the search restarted", () => {
    expect(view({ step: { status: "loading" } })).toContain("Loading more products");
    expect(view({ step: { status: "loading" } })).toMatch(
      /<button[^>]*disabled=""[^>]*>Next<\/button>/,
    );
    const busy = view({ step: { status: "error", reason: "busy" } });
    expect(busy).toContain("Search providers are busy");
    expect(busy).toMatch(/<button[^>]*>Try again<\/button>/);
    const gone = view({ step: { status: "error", reason: "unavailable" } });
    expect(gone).toContain("This search can&#x27;t be continued any more.");
    expect(gone).not.toContain("Try again");
    expect(view({ step: { status: "idle", nothingNew: true } })).toContain(
      "No new products in that batch yet",
    );
    expect(view({ restarted: true })).toContain("started over from the first page");
  });
});

describe("FragrancesReferenceButton", () => {
  const make = (kind: "results" | "compare", count: number) =>
    parseFragrancesPart({
      v: 1,
      kind,
      search_id: "f1",
      title: "Fragrance picks",
      items: Array.from({ length: count }, (_, i) => ({
        id: `f${i}`,
        house: "H",
        name: `N${i}`,
        concentration: null,
        reasons: [],
        status: "found",
      })),
    })!;
  const render = (part: ReturnType<typeof make>, current = false) =>
    renderToStaticMarkup(
      createElement(FragrancesReferenceButton, { part, current, onOpen: () => {} }),
    );

  it("is registered as a data part", () => {
    expect(dataParts.DATA_PARTS.by_name).toHaveProperty("fragrances");
  });

  it("counts results, singular for one", () => {
    expect(render(make("results", 6))).toContain("View results");
    expect(render(make("results", 6))).toContain("6 fragrances");
    expect(render(make("results", 1))).toContain("1 fragrance<");
  });

  it("says compare for a compare part", () => {
    expect(render(make("compare", 2))).toContain("Compare 2 fragrances");
  });

  it("carries aria-controls and aria-current only while current", () => {
    expect(render(make("results", 2), true)).toContain('aria-current="true"');
    expect(render(make("results", 2), true)).toContain("aria-controls");
    expect(render(make("results", 2))).not.toContain("aria-current");
  });
});

describe("fragrance view live region", () => {
  const part = parseFragrancesPart({
    v: 1,
    kind: "results",
    search_id: "f1",
    title: "Fragrance picks",
    items: [
      {
        id: "f1",
        house: "Maison",
        name: "Nuit",
        concentration: null,
        reasons: [],
        status: "found",
      },
    ],
  })!;
  const html = renderToStaticMarkup(
    createElement(ResultsView, {
      snapshot: snapshot({ selected: { ...REF, title: "Fragrance picks", fragrances: part } }),
      titleId: "results-title",
      onNext: noop,
      onPrevious: noop,
      onRetry: noop,
      onClose: noop,
    }),
  );

  it("announces only a short status, never the card list", () => {
    const live = [...html.matchAll(/<[^>]*aria-live="polite"[^>]*>(.*?)<\/(?:p|div|span)>/g)];
    expect(live).toHaveLength(1);
    expect(live[0]?.[1]).toBe("Loading fragrance details");
    expect(live[0]?.[1]).not.toContain("Nuit");
    expect(html).toContain("Nuit");
  });
});

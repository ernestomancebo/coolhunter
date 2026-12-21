/** The product cards of a catalog search: what the stored part holds, and what the API returns. */

export type ProductRef = { product_id: string; variant_id: string | null };
export type ProductsPartData = { country: string; items: ProductRef[] };

export type ProductCard =
  | { kind: "gone" }
  | {
      kind: "card";
      title: string;
      imageUrl: string | null;
      price: string | null;
      seller: string | null;
      size: string | null;
      /** The shop's own link, never altered: its query parameters carry the attribution. */
      url: string;
    };

/** The most ids `/v1/products` takes in one request. */
export const MAX_IDS = 24;

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** The refs of a list, or null when any entry is not a ref. */
function parseRefs(entries: unknown[]): ProductRef[] | null {
  const items: ProductRef[] = [];
  for (const item of entries) {
    if (!isRecord(item)) return null;
    const { product_id: productId, variant_id: variantId } = item;
    if (typeof productId !== "string" || productId === "") return null;
    if (variantId !== undefined && variantId !== null && typeof variantId !== "string") return null;
    items.push({ product_id: productId, variant_id: variantId ?? null });
  }
  return items;
}

/** The part's items and country, or null when it is malformed or has nothing to show. */
export function parseProductsPart(data: unknown): ProductsPartData | null {
  if (!isRecord(data) || !Array.isArray(data.items) || !isRecord(data.filters)) return null;
  const country = data.filters.country;
  if (typeof country !== "string" || !/^[A-Za-z]{2}$/.test(country)) return null;
  const items = parseRefs(data.items);
  if (!items || items.length === 0) return null;
  return { country: country.toUpperCase(), items: items.slice(0, MAX_IDS) };
}

/**
 * The most cards one search renders in the chat. The part keeps every ranked ref
 * (up to 24); until the results workspace pages through them, the chat shows the
 * first six. The results workspace task removes this cap.
 */
export const CHAT_CARDS = 6;

/** The part as the chat renders it: its first CHAT_CARDS refs. */
export function chatCards(part: ProductsPartData): ProductsPartData {
  if (part.items.length <= CHAT_CARDS) return part;
  return { ...part, items: part.items.slice(0, CHAT_CARDS) };
}

/** The `/api/products` request for a part. */
export function productsUrl(part: ProductsPartData): string {
  const ids = part.items.map((i) =>
    i.variant_id ? `${i.product_id}:${i.variant_id}` : i.product_id,
  );
  const params = new URLSearchParams({ ids: ids.join(","), country: part.country });
  return `/api/products?${params.toString()}`;
}

const text = (value: unknown): string | null =>
  typeof value === "string" && value.trim() !== "" ? value : null;

const isWebUrl = (value: string): boolean => /^https?:\/\//i.test(value);

/**
 * A card price in the reader's locale ("$29.90", "¥5,000"); "<price> <currency>" when
 * Intl does not take the currency or the price is not a plain number.
 */
export function formatPrice(price: string, currency: string | null, locale?: string): string {
  if (!currency) return price;
  const fallback = `${price} ${currency}`;
  if (!/^\d+(\.\d+)?$/.test(price)) return fallback;
  try {
    return new Intl.NumberFormat(locale, { style: "currency", currency }).format(Number(price));
  } catch {
    return fallback;
  }
}

/**
 * Card view models for a response, matched to the request BY POSITION: the response's
 * variant_id is the resolved one, so it need not equal what was asked for.
 * Null when the response does not line up with the request.
 */
export function toCards(items: ProductRef[], response: unknown): ProductCard[] | null {
  if (!isRecord(response) || !Array.isArray(response.products)) return null;
  if (response.products.length !== items.length) return null;
  return response.products.map((entry): ProductCard => {
    if (!isRecord(entry) || entry.gone === true) return { kind: "gone" };
    const title = text(entry.title);
    const url = text(entry.url);
    if (!title || !url || !isWebUrl(url)) return { kind: "gone" };
    const image = text(entry.image_url);
    const price = text(entry.price);
    const currency = text(entry.currency);
    return {
      kind: "card",
      title,
      imageUrl: image && isWebUrl(image) ? image : null,
      price: price ? formatPrice(price, currency) : null,
      seller: text(entry.seller),
      size: text(entry.size),
      url,
    };
  });
}

export type ProductsState =
  | { status: "loading" }
  | { status: "error"; reason: "busy" | "unavailable" | "failed" }
  | { status: "ready"; cards: ProductCard[] };

/**
 * What a response of this status and body means for the cards. 503 is the catalog being
 * busy; 404 is the catalog switched off, so the items are not coming back.
 */
export function stateFor(status: number, body: unknown, items: ProductRef[]): ProductsState {
  if (status === 503) return { status: "error", reason: "busy" };
  if (status === 404) return { status: "error", reason: "unavailable" };
  const cards = status === 200 ? toCards(items, body) : null;
  return cards ? { status: "ready", cards } : { status: "error", reason: "failed" };
}

/** The longest provider cursor the API takes back. */
export const MAX_CURSOR = 2048;

/** Why a candidate ranked where it did: evidence-backed reasons, and what is not known. */
export type ProductMatch = { reasons: string[]; unverified: string[] };

/** A further catalog batch of a recorded search; the first batch is the part's own items. */
export type SearchPage = {
  items: ProductRef[];
  matches: ProductMatch[];
  nextCursor: string | null;
};

/** The signed-in route that pages a conversation's recorded search. */
export function searchPagesUrl(conversationId: string, searchId: string): string {
  return `/api/conversations/${encodeURIComponent(conversationId)}/searches/${encodeURIComponent(searchId)}/pages`;
}

/**
 * The request body: the cursor alone. The part's cursor for the first further batch, then
 * the `nextCursor` the last page returned; the query and filters are the recorded search's.
 */
export function searchPageBody(cursor: string): string {
  return JSON.stringify({ cursor });
}

const isTexts = (value: unknown): value is string[] =>
  Array.isArray(value) && value.every((v) => typeof v === "string");

/** A page answer, or null when it does not hold one match per ref, at most MAX_IDS refs. */
export function parseSearchPage(body: unknown): SearchPage | null {
  if (!isRecord(body) || !Array.isArray(body.items) || !Array.isArray(body.matches)) return null;
  if (body.items.length > MAX_IDS || body.matches.length !== body.items.length) return null;
  const items = parseRefs(body.items);
  if (!items) return null;
  const matches: ProductMatch[] = [];
  for (const match of body.matches) {
    if (!isRecord(match) || !isTexts(match.reasons) || !isTexts(match.unverified)) return null;
    matches.push({ reasons: match.reasons, unverified: match.unverified });
  }
  const next = body.next_cursor;
  if (next !== null && (typeof next !== "string" || next === "" || next.length > MAX_CURSOR)) {
    return null;
  }
  return { items, matches, nextCursor: next };
}

export type SearchPageState =
  | { status: "ready"; page: SearchPage }
  /**
   * The cursor expired: `restart` is the search's first batch, fetched again. Replace the
   * loaded pages with it and start at page one; it is never the batch after the one shown.
   */
  | { status: "stale"; restart: SearchPage }
  | { status: "error"; reason: "busy" | "unavailable" | "failed" };

/**
 * What a page response means. 409 stale-page carries the restarted batch (without a valid
 * one the upstream failed); 503 is the catalog busy; 404 is the catalog off, or the
 * conversation or search gone.
 */
export function searchPageStateFor(status: number, body: unknown): SearchPageState {
  if (status === 409 && isRecord(body) && body.type === "stale-page") {
    const restart = parseSearchPage(body.restart);
    return restart ? { status: "stale", restart } : { status: "error", reason: "failed" };
  }
  if (status === 503) return { status: "error", reason: "busy" };
  if (status === 404) return { status: "error", reason: "unavailable" };
  const page = status === 200 ? parseSearchPage(body) : null;
  return page ? { status: "ready", page } : { status: "error", reason: "failed" };
}

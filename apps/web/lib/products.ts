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

/** The part's items and country, or null when it is malformed or has nothing to show. */
export function parseProductsPart(data: unknown): ProductsPartData | null {
  if (!isRecord(data) || !Array.isArray(data.items) || !isRecord(data.filters)) return null;
  const country = data.filters.country;
  if (typeof country !== "string" || !/^[A-Za-z]{2}$/.test(country)) return null;
  const items: ProductRef[] = [];
  for (const item of data.items) {
    if (!isRecord(item)) return null;
    const { product_id: productId, variant_id: variantId } = item;
    if (typeof productId !== "string" || productId === "") return null;
    if (variantId !== undefined && variantId !== null && typeof variantId !== "string") return null;
    items.push({ product_id: productId, variant_id: variantId ?? null });
  }
  if (items.length === 0) return null;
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

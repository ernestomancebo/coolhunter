import { describe, expect, it, vi } from "vitest";
import type { ProductMatch, ProductRef, ProductsState, SearchPageState } from "@/lib/products";
import {
  afterRun,
  MAX_BATCHES_PER_STEP,
  MAX_PAGES,
  MAX_REFERENCES,
  PAGE_SIZE,
  parseProfilePart,
  type ResultsDeps,
  type SearchReference,
  SearchResultsController,
  toReference,
} from "@/lib/search-results-controller";

const refs = (prefix: string, count: number, from = 0): ProductRef[] =>
  Array.from({ length: count }, (_, i) => ({
    product_id: `${prefix}${from + i}`,
    variant_id: null,
  }));

const noMatch = (items: ProductRef[]): ProductMatch[] => items.map(() => ({ reasons: [] }));

const reference = (
  searchId: string,
  items: ProductRef[],
  cursor: string | null = null,
  conversationId = "conv-1",
): SearchReference => ({
  conversationId,
  searchId,
  title: `Search ${searchId}`,
  country: "ES",
  filters: { country: "ES", maxPrice: null, currency: null, sizes: [], colours: [], gender: null },
  items,
  matches: items.map((item) => ({ reasons: [`fits ${item.product_id}`] })),
  cursor,
  fragrances: null,
});

const ready = (items: ProductRef[]): ProductsState => ({
  status: "ready",
  cards: items.map((item) => ({
    kind: "card",
    title: item.product_id,
    imageUrl: null,
    price: "€10.00",
    seller: "Shop",
    size: null,
    available: true,
    url: `https://shop.example.com/${item.product_id}`,
  })),
});

const page = (items: ProductRef[], nextCursor: string | null): SearchPageState => ({
  status: "ready",
  page: { items, matches: noMatch(items), nextCursor },
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

function setup(overrides: Partial<ResultsDeps> = {}, desktop = true) {
  const lookup = vi.fn<ResultsDeps["lookup"]>(async (items) => ready(items));
  const nextBatch = vi.fn<ResultsDeps["nextBatch"]>(async () => page([], null));
  const deps: ResultsDeps = { lookup, nextBatch, isDesktop: () => desktop, ...overrides };
  const controller = new SearchResultsController(deps);
  controller.reset("thread-1");
  return { controller, lookup, nextBatch, deps };
}

const ref24 = reference("s24", refs("a", 24), "c1");
const olderRef = reference("old", refs("o", 3));

describe("toReference", () => {
  const part = {
    searchId: null,
    title: "old coat",
    query: "old coat",
    country: "US",
    filters: {
      country: "US",
      maxPrice: null,
      currency: null,
      sizes: [],
      colours: [],
      gender: null,
    },
    items: refs("p", 2),
    matches: noMatch(refs("p", 2)),
    cursor: "old-2",
  };

  it("keeps a part stored without a search id to its stored page, with no way to page on", () => {
    const ref = toReference(part, "conv-1", "msg-9");
    expect(ref.searchId).toBe("message:msg-9");
    expect(ref.cursor).toBeNull();
    expect(ref.items).toEqual(part.items);
  });

  it("keeps the cursor of a part with a search id in a conversation with a server id", () => {
    expect(toReference({ ...part, searchId: "s1" }, "conv-1", "msg-9").cursor).toBe("old-2");
    expect(toReference({ ...part, searchId: "s1" }, null, "msg-9").cursor).toBeNull();
  });
});

describe("SearchResultsController paging", () => {
  it("browses the loaded refs six at a time and fetches the next batch only when they run out", async () => {
    const nextBatch = vi.fn<ResultsDeps["nextBatch"]>(async () => page(refs("b", 10), "c2"));
    const { controller } = setup({ nextBatch });
    controller.select(ref24, "new");
    expect(controller.snapshot().open).toBe(true); // desktop
    expect(controller.snapshot().pageRefs).toEqual(ref24.items.slice(0, 6));
    await controller.next();
    expect(controller.snapshot().pageRefs).toEqual(ref24.items.slice(6, 12));
    expect(nextBatch).not.toHaveBeenCalled();
    await controller.next();
    await controller.next();
    await controller.next();
    expect(nextBatch).toHaveBeenCalledTimes(1);
    expect(nextBatch.mock.calls[0]![1]).toBe("c1");
    expect(controller.snapshot().page).toBe(5);
    expect(controller.snapshot().pageRefs).toEqual(refs("b", 6));
    controller.select(olderRef, "button");
    expect(controller.snapshot().selected?.searchId).toBe(olderRef.searchId);
    controller.select(ref24, "button");
    expect(controller.snapshot().page).toBe(5);
  });

  it("goes back through visited pages without asking for anything new", async () => {
    const { controller, nextBatch } = setup();
    controller.select(ref24, "button");
    expect(controller.snapshot().hasPrevious).toBe(false);
    controller.previous();
    expect(controller.snapshot().page).toBe(1);
    await controller.next();
    await controller.next();
    controller.previous();
    expect(controller.snapshot().page).toBe(2);
    expect(controller.snapshot().pageRefs).toEqual(ref24.items.slice(6, 12));
    expect(controller.snapshot().hasPrevious).toBe(true);
    await controller.next();
    expect(controller.snapshot().page).toBe(3);
    expect(nextBatch).not.toHaveBeenCalled();
  });

  it("asks for later batches with the cursor the previous batch returned", async () => {
    const nextBatch = vi
      .fn<ResultsDeps["nextBatch"]>()
      .mockResolvedValueOnce(page(refs("b", 6), "c2"))
      .mockResolvedValueOnce(page(refs("d", 6), null));
    const { controller } = setup({ nextBatch });
    controller.select(reference("s", refs("a", 6), "c1"), "button");
    await controller.next();
    await controller.next();
    expect(nextBatch.mock.calls.map((call) => call[1])).toEqual(["c1", "c2"]);
    expect(controller.snapshot().pageRefs).toEqual(refs("d", 6));
  });

  it("fills a short page from the next batch without skipping any ref", async () => {
    // a tokenless catalog returns 10 products a batch: page two needs the next batch
    const nextBatch = vi.fn<ResultsDeps["nextBatch"]>(async () => page(refs("b", 10), "c2"));
    const { controller } = setup({ nextBatch });
    controller.select(reference("s10", refs("a", 10), "c1"), "button");
    await controller.next();
    expect(controller.snapshot().pageRefs).toEqual([...refs("a", 4, 6), ...refs("b", 2)]);
    await controller.next();
    expect(controller.snapshot().pageRefs).toEqual(refs("b", 6, 2));
    expect(nextBatch).toHaveBeenCalledTimes(1);
  });

  it("ends when the provider has nothing more, and says so", async () => {
    const nextBatch = vi.fn<ResultsDeps["nextBatch"]>(async () => page(refs("b", 3), null));
    const { controller } = setup({ nextBatch });
    controller.select(reference("s8", refs("a", 8), "c1"), "button");
    await controller.next();
    expect(controller.snapshot().pageRefs).toEqual([...refs("a", 2, 6), ...refs("b", 3)]);
    expect(controller.snapshot().hasNext).toBe(false);
    expect(controller.snapshot().end).toBe("exhausted");
    await controller.next();
    expect(nextBatch).toHaveBeenCalledTimes(1);
    expect(controller.snapshot().page).toBe(2);
  });

  it("does not page past the refs of a search without a cursor", async () => {
    const { controller, nextBatch } = setup();
    controller.select(reference("s8", refs("a", 8)), "button");
    expect(controller.snapshot().hasNext).toBe(true);
    await controller.next();
    expect(controller.snapshot().pageRefs).toEqual(refs("a", 2, 6));
    expect(controller.snapshot().hasNext).toBe(false);
    expect(controller.snapshot().end).toBe("exhausted");
    expect(nextBatch).not.toHaveBeenCalled();
  });

  it("restarts at page one with the fresh first batch when the cursor went stale", async () => {
    const restart = refs("r", 4);
    const nextBatch = vi
      .fn<ResultsDeps["nextBatch"]>()
      .mockResolvedValueOnce({
        status: "stale",
        restart: { items: restart, matches: noMatch(restart), nextCursor: "r2" },
      })
      .mockResolvedValueOnce(page(refs("n", 6), null));
    const { controller } = setup({ nextBatch });
    controller.select(reference("s", refs("a", 6), "old-cursor"), "button");
    await controller.next();
    const snap = controller.snapshot();
    expect(snap.page).toBe(1);
    expect(snap.restarted).toBe(true);
    expect(snap.pageRefs).toEqual(restart);
    expect(snap.hasPrevious).toBe(false);
    expect(snap.hasNext).toBe(true);
    await controller.next();
    expect(nextBatch.mock.calls[1]![1]).toBe("r2");
    expect(controller.snapshot().page).toBe(2);
    expect(controller.snapshot().pageRefs).toEqual(refs("n", 6));
    expect(controller.snapshot().restarted).toBe(false);
  });

  it("keeps paging after an empty restarted batch that still has a cursor", async () => {
    const nextBatch = vi
      .fn<ResultsDeps["nextBatch"]>()
      .mockResolvedValueOnce({
        status: "stale",
        restart: { items: [], matches: [], nextCursor: "r2" },
      })
      .mockResolvedValueOnce(page(refs("n", 3), null));
    const { controller } = setup({ nextBatch });
    controller.select(reference("s", refs("a", 6), "c1"), "button");
    await controller.next();
    expect(controller.snapshot().pageRefs).toEqual([]);
    expect(controller.snapshot().hasNext).toBe(true);
    expect(controller.snapshot().end).toBeNull();
    await controller.next();
    expect(controller.snapshot().pageRefs).toEqual(refs("n", 3));
    expect(controller.snapshot().page).toBe(1);
  });

  it("asks a bounded number of batches for one step, then lets the shopper try again", async () => {
    const nextBatch = vi.fn<ResultsDeps["nextBatch"]>(async () => page([], "again"));
    const { controller } = setup({ nextBatch });
    controller.select(reference("s", refs("a", 6), "c1"), "button");
    await controller.next();
    // each batch is one provider call: an all-excluded batch comes back empty with its cursor
    expect(nextBatch.mock.calls.length).toBe(MAX_BATCHES_PER_STEP);
    expect(controller.snapshot().page).toBe(1);
    expect(controller.snapshot().hasNext).toBe(true);
    expect(controller.snapshot().step).toEqual({ status: "idle", nothingNew: true });
  });

  it("drops refs it already holds from later batches and from the part itself", async () => {
    const nextBatch = vi.fn<ResultsDeps["nextBatch"]>(async () =>
      page([...refs("a", 2), ...refs("b", 6)], null),
    );
    const { controller } = setup({ nextBatch });
    const items = [...refs("a", 6), ...refs("a", 1)];
    controller.select(reference("s", items, "c1"), "button");
    expect(controller.snapshot().pageRefs).toEqual(refs("a", 6));
    expect(controller.snapshot().loaded).toBe(6);
    await controller.next();
    expect(controller.snapshot().pageRefs).toEqual(refs("b", 6));
    expect(controller.snapshot().loaded).toBe(12);
  });

  it("keeps each ref's match reasons beside it", async () => {
    const { controller } = setup();
    controller.select(ref24, "button");
    await controller.next();
    expect(controller.snapshot().pageMatches[0]).toEqual({ reasons: ["fits a6"] });
  });

  it("stops at the page bound and says it is the bound, not the end", async () => {
    let n = 0;
    const nextBatch = vi.fn<ResultsDeps["nextBatch"]>(async () => {
      n += 1;
      return page(refs(`b${n}-`, 24), `c${n}`);
    });
    const { controller } = setup({ nextBatch });
    controller.select(reference("s", refs("a", 24), "c0"), "button");
    for (let i = 0; i < MAX_PAGES + 3; i++) await controller.next();
    const snap = controller.snapshot();
    expect(snap.page).toBe(MAX_PAGES);
    expect(snap.hasNext).toBe(false);
    expect(snap.end).toBe("limit");
    controller.previous();
    expect(controller.snapshot().page).toBe(MAX_PAGES - 1);
    expect(nextBatch.mock.calls.length).toBeLessThanOrEqual(
      Math.ceil((MAX_PAGES * PAGE_SIZE) / 24),
    );
  });
});

describe("SearchResultsController cards", () => {
  it("looks up the cards of the visible page only, with the search's country", async () => {
    const { controller, lookup } = setup();
    controller.select(ref24, "button");
    expect(controller.snapshot().cards).toEqual({ status: "loading" });
    await flush();
    expect(lookup).toHaveBeenCalledTimes(1);
    expect(lookup.mock.calls[0]![0]).toEqual(ref24.items.slice(0, 6));
    expect(lookup.mock.calls[0]![1]).toBe("ES");
    expect(controller.snapshot().cards).toEqual(ready(ref24.items.slice(0, 6)));
  });

  it("shows an empty search as ready with nothing, without a lookup", async () => {
    const { controller, lookup } = setup();
    controller.select(reference("empty", []), "button");
    await flush();
    const snap = controller.snapshot();
    expect(snap.pageRefs).toEqual([]);
    expect(snap.cards).toEqual({ status: "ready", cards: [] });
    expect(snap.hasNext).toBe(false);
    expect(snap.end).toBe("exhausted");
    expect(lookup).not.toHaveBeenCalled();
  });

  it("passes on removed products and an unavailable catalog as they come", async () => {
    const lookup = vi
      .fn<ResultsDeps["lookup"]>()
      .mockResolvedValueOnce({ status: "ready", cards: [{ kind: "gone" }] })
      .mockResolvedValueOnce({ status: "error", reason: "unavailable" });
    const { controller } = setup({ lookup });
    controller.select(reference("one", refs("a", 1)), "button");
    await flush();
    expect(controller.snapshot().cards).toEqual({ status: "ready", cards: [{ kind: "gone" }] });
    controller.select(reference("two", refs("b", 1)), "button");
    await flush();
    expect(controller.snapshot().cards).toEqual({ status: "error", reason: "unavailable" });
  });

  it("reads a lookup that throws as a failure", async () => {
    const lookup = vi.fn<ResultsDeps["lookup"]>(async () => {
      throw new Error("network");
    });
    const { controller } = setup({ lookup });
    controller.select(ref24, "button");
    await flush();
    expect(controller.snapshot().cards).toEqual({ status: "error", reason: "failed" });
  });

  it("retries the cards of the same page after a failure", async () => {
    const lookup = vi
      .fn<ResultsDeps["lookup"]>()
      .mockResolvedValueOnce(ready(ref24.items.slice(0, 6)))
      .mockResolvedValueOnce({ status: "error", reason: "failed" })
      .mockImplementation(async (items) => ready(items));
    const { controller } = setup({ lookup });
    controller.select(ref24, "button");
    await controller.next();
    expect(controller.snapshot().cards).toEqual({ status: "error", reason: "failed" });
    await controller.retry();
    expect(controller.snapshot().page).toBe(2);
    expect(lookup.mock.calls[2]![0]).toEqual(ref24.items.slice(6, 12));
    expect(controller.snapshot().cards).toEqual(ready(ref24.items.slice(6, 12)));
  });

  it("retries a failed batch for the same target page, keeping the page shown", async () => {
    const nextBatch = vi
      .fn<ResultsDeps["nextBatch"]>()
      .mockResolvedValueOnce({ status: "error", reason: "busy" })
      .mockResolvedValueOnce(page(refs("b", 6), null));
    const { controller } = setup({ nextBatch });
    controller.select(reference("s", refs("a", 6), "c1"), "button");
    await controller.next();
    expect(controller.snapshot().page).toBe(1);
    expect(controller.snapshot().step).toEqual({ status: "error", reason: "busy" });
    await controller.retry();
    expect(nextBatch.mock.calls.map((call) => call[1])).toEqual(["c1", "c1"]);
    expect(controller.snapshot().page).toBe(2);
    expect(controller.snapshot().step).toEqual({ status: "idle", nothingNew: false });
  });

  it("tells an unavailable search apart from a failed one", async () => {
    const nextBatch = vi.fn<ResultsDeps["nextBatch"]>(async () => ({
      status: "error",
      reason: "unavailable",
    }));
    const { controller } = setup({ nextBatch });
    controller.select(reference("s", refs("a", 6), "c1"), "button");
    await controller.next();
    expect(controller.snapshot().step).toEqual({ status: "error", reason: "unavailable" });
  });

  it("sends one batch request however often Next is pressed while it runs", async () => {
    const pending = deferred<SearchPageState>();
    const nextBatch = vi.fn<ResultsDeps["nextBatch"]>(() => pending.promise);
    const { controller } = setup({ nextBatch });
    controller.select(reference("s", refs("a", 6), "c1"), "button");
    const first = controller.next();
    const second = controller.next();
    expect(controller.snapshot().step).toEqual({ status: "loading" });
    pending.resolve(page(refs("b", 6), null));
    await Promise.all([first, second]);
    expect(nextBatch).toHaveBeenCalledTimes(1);
    expect(controller.snapshot().page).toBe(2);
  });
});

describe("SearchResultsController selection", () => {
  it("reopens the same reference at the page it was left on", async () => {
    const { controller } = setup();
    controller.select(ref24, "button");
    await controller.next();
    controller.close();
    expect(controller.snapshot().open).toBe(false);
    expect(controller.snapshot().selected?.searchId).toBe("s24");
    controller.select(ref24, "button");
    expect(controller.snapshot().open).toBe(true);
    expect(controller.snapshot().page).toBe(2);
  });

  it("opens a newer refinement at page one", async () => {
    const { controller } = setup();
    controller.select(ref24, "new");
    await controller.next();
    controller.select(reference("refined", refs("z", 12)), "new");
    expect(controller.snapshot().selected?.searchId).toBe("refined");
    expect(controller.snapshot().page).toBe(1);
    expect(controller.snapshot().open).toBe(true);
  });

  it("leaves a new search in the chat on mobile until its button is pressed", () => {
    const { controller } = setup({}, false);
    controller.select(ref24, "new");
    expect(controller.snapshot().open).toBe(false);
    expect(controller.snapshot().selected).toBeNull();
    controller.select(ref24, "button");
    expect(controller.snapshot().open).toBe(true);
  });

  it("does not reopen a dismissed panel when the same new search is announced again", () => {
    const { controller } = setup();
    controller.select(ref24, "new");
    controller.close();
    controller.select(ref24, "new");
    expect(controller.snapshot().open).toBe(false);
  });

  it("clears everything when the thread changes or the account is forgotten", async () => {
    const { controller } = setup();
    controller.select(ref24, "button");
    await controller.next();
    controller.reset("thread-2");
    expect(controller.snapshot()).toMatchObject({ open: false, selected: null, page: 1 });
    controller.select(ref24, "button");
    expect(controller.snapshot().page).toBe(1);
    controller.close();
    // the same id after a reset is a fresh search again
    controller.reset("thread-2");
    controller.select(ref24, "new");
    expect(controller.snapshot().open).toBe(true);
  });

  it("forgets the oldest reference beyond the bound, keeping the newer ones' pages", async () => {
    const { controller } = setup();
    const all = Array.from({ length: MAX_REFERENCES + 1 }, (_, i) =>
      reference(`s${i}`, refs(`x${i}-`, 12)),
    );
    for (const ref of all) {
      controller.select(ref, "button");
      await controller.next();
    }
    controller.select(all[0]!, "button");
    expect(controller.snapshot().page).toBe(1);
    controller.select(all[MAX_REFERENCES]!, "button");
    expect(controller.snapshot().page).toBe(2);
  });

  it("tells its listeners about every change", async () => {
    const { controller } = setup();
    const listener = vi.fn();
    const off = controller.subscribe(listener);
    controller.select(ref24, "button");
    expect(listener).toHaveBeenCalled();
    off();
    listener.mockClear();
    controller.close();
    expect(listener).not.toHaveBeenCalled();
  });
});

describe("SearchResultsController late answers", () => {
  it("ignores a lookup that answers after another search was selected", async () => {
    const slow = deferred<ProductsState>();
    const lookup = vi
      .fn<ResultsDeps["lookup"]>()
      .mockImplementationOnce(() => slow.promise)
      .mockImplementation(async (items) => ready(items));
    const { controller } = setup({ lookup });
    controller.select(ref24, "button");
    const signal = lookup.mock.calls[0]![2];
    controller.select(olderRef, "button");
    expect(signal.aborted).toBe(true);
    await flush();
    slow.resolve(ready(refs("late", 6)));
    await flush();
    expect(controller.snapshot().cards).toEqual(ready(olderRef.items));
  });

  it("ignores a batch that answers after the thread changed", async () => {
    const slow = deferred<SearchPageState>();
    const nextBatch = vi.fn<ResultsDeps["nextBatch"]>(() => slow.promise);
    const { controller } = setup({ nextBatch });
    controller.select(reference("s", refs("a", 6), "c1"), "button");
    const step = controller.next();
    expect(nextBatch.mock.calls[0]![2].aborted).toBe(false);
    controller.reset("thread-2");
    expect(nextBatch.mock.calls[0]![2].aborted).toBe(true);
    slow.resolve(page(refs("late", 6), null));
    await step;
    expect(controller.snapshot()).toMatchObject({ selected: null, open: false, page: 1 });
  });

  it("ignores a batch that answers after another search was selected", async () => {
    const slow = deferred<SearchPageState>();
    const nextBatch = vi.fn<ResultsDeps["nextBatch"]>(() => slow.promise);
    const { controller } = setup({ nextBatch });
    const first = reference("s", refs("a", 6), "c1");
    controller.select(first, "button");
    const step = controller.next();
    controller.select(olderRef, "button");
    slow.resolve(page(refs("late", 6), null));
    await step;
    expect(controller.snapshot().selected?.searchId).toBe("old");
    expect(controller.snapshot().pageRefs).toEqual(olderRef.items);
    controller.select(first, "button");
    expect(controller.snapshot().page).toBe(1);
    expect(controller.snapshot().step).toEqual({ status: "idle", nothingNew: false });
  });
});

describe("what a finished run means for the workspace", () => {
  const products = {
    type: "data",
    name: "products",
    data: { search_id: "s9", query: "linen", filters: { country: "ES" }, cursor: null, items: [] },
  };

  it("reads a profile part, with the forgotten flag only when the part says so", () => {
    expect(parseProfilePart({ summary: "" })).toEqual({ summary: "", forgotten: false });
    expect(parseProfilePart({ summary: "", forgotten: true })).toEqual({
      summary: "",
      forgotten: true,
    });
    expect(parseProfilePart({ summary: " Size M " })).toEqual({
      summary: "Size M",
      forgotten: false,
    });
    expect(parseProfilePart(null)).toEqual({ summary: "", forgotten: false });
    expect(parseProfilePart({ summary: 3, forgotten: "yes" })).toEqual({
      summary: "",
      forgotten: false,
    });
  });

  it("announces the run's searches as references of the conversation", () => {
    const outcome = afterRun([{ type: "text", text: "hi" }, products], "msg-9", "conv-9");
    expect(outcome.forgotten).toBe(false);
    expect(outcome.searches.map((ref) => [ref.conversationId, ref.searchId])).toEqual([
      ["conv-9", "s9"],
    ]);
  });

  it("does not clear the workspace when the profile is merely empty", () => {
    const emptied = { type: "data", name: "profile", data: { summary: "" } };
    expect(afterRun([emptied], "m", "c").forgotten).toBe(false);
  });

  it("clears the workspace on forget-me", () => {
    const forgot = { type: "data", name: "profile", data: { summary: "", forgotten: true } };
    expect(afterRun([forgot], "m", "c")).toEqual({ searches: [], compares: [], forgotten: true });
  });

  it("skips malformed parts", () => {
    expect(
      afterRun([{ type: "data", name: "products", data: "x" }, { type: "data" }, null], "m", "c"),
    ).toEqual({ searches: [], compares: [], forgotten: false });
  });
});

describe("fragrance references", () => {
  const fragrancePart = (kind: "results" | "compare") => ({
    type: "data",
    name: "fragrances",
    data: {
      v: 1,
      kind,
      search_id: `f-${kind}`,
      title: "Fragrance picks",
      items: [
        { id: "a", house: "H", name: "A", concentration: null, reasons: [], status: "found" },
        { id: "b", house: "H", name: "B", concentration: null, reasons: [], status: "found" },
      ],
      taste_used: [],
      generic: false,
      relaxed: false,
      nothing_matched: false,
    },
  });
  const fragranceRef = () =>
    afterRun([fragrancePart("results")], "m", "conv-1").searches[0] as SearchReference;

  it("puts a results part in searches and a compare part only in compares", () => {
    const outcome = afterRun([fragrancePart("results"), fragrancePart("compare")], "m", "conv-1");
    expect(outcome.searches.map((r) => r.searchId)).toEqual(["f-results"]);
    expect(outcome.compares.map((r) => r.searchId)).toEqual(["f-compare"]);
    const ref = outcome.searches[0]!;
    expect(ref).toMatchObject({ items: [], matches: [], cursor: null, country: "" });
    expect(ref.fragrances?.items).toHaveLength(2);
  });

  it("keeps a clothing-only run unchanged", () => {
    expect(afterRun([], "m", "c")).toEqual({ searches: [], compares: [], forgotten: false });
  });

  it("selects, opens and closes without a lookup or a batch", () => {
    const lookup = vi.fn();
    const nextBatch = vi.fn();
    const controller = new SearchResultsController({
      lookup,
      nextBatch,
      isDesktop: () => true,
    });
    const ref = fragranceRef();
    controller.select(ref, "button");
    expect(controller.snapshot().open).toBe(true);
    expect(controller.snapshot().selected).toBe(ref);
    expect(controller.snapshot().hasNext).toBe(false);
    void controller.next();
    void controller.retry();
    controller.close();
    expect(controller.snapshot().open).toBe(false);
    controller.select(ref, "new");
    expect(lookup).not.toHaveBeenCalled();
    expect(nextBatch).not.toHaveBeenCalled();
  });
});

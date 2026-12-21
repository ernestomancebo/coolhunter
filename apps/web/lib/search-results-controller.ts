/**
 * The results workspace as a state machine, free of React.
 *
 * A search reference is one data-products part: its ranked refs (the first batch) and the
 * provider cursor after them. The controller pages them six at a time, and only when the loaded
 * refs cannot fill the next page asks for the next provider batch (no batch size is assumed: a
 * tokenless catalog returns fewer than 24). Every visited page is recorded as a range of the
 * loaded refs, so going back shows the same products and a short page never skips a ref.
 *
 * Late answers are dropped: each lookup and batch request has its own AbortController, and is
 * also checked against a generation that moves on every selection of another search and every
 * reset (thread change or forget-me).
 *
 * Bounds, for one browser session: at most MAX_REFERENCES searches keep their loaded refs and
 * last viewed page (the least recently selected is forgotten first, and reopens at page one);
 * each keeps at most MAX_PAGES pages (MAX_PAGES * PAGE_SIZE refs); one Next asks for at most
 * MAX_BATCHES_PER_STEP provider batches. A batch is one provider call (an empty one comes back
 * with its cursor, and the step asks for the next); a stale one is at most two and ends the
 * step.
 */
import { type FragrancesPartData, parseFragrancesPart } from "./fragrances";
import {
  type ProductMatch,
  type ProductRef,
  type ProductsPartData,
  type ProductsState,
  parseProductsPart,
  type SearchFiltersView,
  type SearchPage,
  type SearchPageState,
} from "./products";

export const PAGE_SIZE = 6;
export const MAX_REFERENCES = 8;
export const MAX_PAGES = 20;
export const MAX_BATCHES_PER_STEP = 3;

export type ProductMatchView = ProductMatch;

/** One search the conversation ran: what its button opens. Immutable. */
export type SearchReference = {
  conversationId: string;
  searchId: string;
  title: string;
  country: string;
  filters: SearchFiltersView;
  items: ProductRef[];
  matches: ProductMatchView[];
  /** The cursor for the first further batch; null when nothing further can be fetched. */
  cursor: string | null;
  /** Set for a fragrance find or compare: such a reference has no products and never pages. */
  fragrances: FragrancesPartData | null;
};

/** The reference for a fragrance part: shown from the part itself, with nothing to look up. */
export function fragrancesReference(
  part: FragrancesPartData,
  conversationId: string | null,
): SearchReference {
  return {
    conversationId: conversationId ?? "",
    searchId: part.searchId,
    title: part.title,
    country: "",
    filters: { country: "", maxPrice: null, currency: null, sizes: [], colours: [], gender: null },
    items: [],
    matches: [],
    cursor: null,
    fragrances: part,
  };
}

/**
 * The reference for a parsed part. A part stored before searches had an id, or one in a
 * conversation without a server id yet, is identified by its message and cannot fetch further.
 */
export function toReference(
  part: ProductsPartData,
  conversationId: string | null,
  messageId: string,
): SearchReference {
  const pageable = part.searchId !== null && conversationId !== null;
  return {
    conversationId: conversationId ?? "",
    searchId: part.searchId ?? `message:${messageId}`,
    title: part.title,
    country: part.country,
    filters: part.filters,
    items: part.items,
    matches: part.matches,
    cursor: pageable ? part.cursor : null,
    fragrances: null,
  };
}

/** A reference's identity in the workspace: its conversation and search. */
export const referenceKey = (ref: SearchReference): string =>
  `${ref.conversationId}\u0000${ref.searchId}`;

/**
 * A data-profile part. `forgotten` is set only by "forget me" (an empty summary alone can mean
 * the last fact was removed), and is what clears the results workspace.
 */
export function parseProfilePart(data: unknown): { summary: string; forgotten: boolean } {
  const record = typeof data === "object" && data !== null ? (data as Record<string, unknown>) : {};
  return {
    summary: typeof record.summary === "string" ? record.summary.trim() : "",
    forgotten: record.forgotten === true,
  };
}

/** What the last assistant message of a finished run means for the workspace. */
export function afterRun(
  content: readonly unknown[],
  messageId: string,
  conversationId: string | null,
): { searches: SearchReference[]; compares: SearchReference[]; forgotten: boolean } {
  const searches: SearchReference[] = [];
  const compares: SearchReference[] = [];
  let forgotten = false;
  for (const part of content) {
    if (typeof part !== "object" || part === null) continue;
    const { type, name, data } = part as { type?: unknown; name?: unknown; data?: unknown };
    if (type !== "data") continue;
    if (name === "products") {
      const parsed = parseProductsPart(data);
      if (parsed) searches.push(toReference(parsed, conversationId, messageId));
    } else if (name === "fragrances") {
      const parsed = parseFragrancesPart(data);
      if (parsed) {
        // a compare never opens by itself: only its button does
        (parsed.kind === "results" ? searches : compares).push(
          fragrancesReference(parsed, conversationId),
        );
      }
    } else if (name === "profile" && parseProfilePart(data).forgotten) {
      forgotten = true;
    }
  }
  return { searches, compares, forgotten };
}

export type ResultsDeps = {
  /** Current details of some refs, through the product lookup endpoint. */
  lookup(refs: ProductRef[], country: string, signal: AbortSignal): Promise<ProductsState>;
  /** The provider batch after `cursor` for a recorded search. */
  nextBatch(ref: SearchReference, cursor: string, signal: AbortSignal): Promise<SearchPageState>;
  /** Whether a new search may open the panel by itself: only beside the chat, on desktop. */
  isDesktop(): boolean;
};

/** Where moving forward stands. `nothingNew`: the last batches held no new product yet. */
export type StepState =
  | { status: "idle"; nothingNew: boolean }
  | { status: "loading" }
  | { status: "error"; reason: "busy" | "unavailable" | "failed" };

export type SearchResultsSnapshot = {
  open: boolean;
  selected: SearchReference | null;
  /** One-based. */
  page: number;
  pageRefs: ProductRef[];
  pageMatches: ProductMatchView[];
  cards: ProductsState;
  step: StepState;
  hasPrevious: boolean;
  hasNext: boolean;
  /** Why there is no next page: the provider ran out, or the session bound was reached. */
  end: "exhausted" | "limit" | null;
  /** The cursor expired and the search started over at page one. */
  restarted: boolean;
  /** Products loaded so far for this search: never a catalog total. */
  loaded: number;
};

type Range = { start: number; end: number };

type Session = {
  ref: SearchReference;
  entries: ProductRef[];
  matches: ProductMatch[];
  seen: Set<string>;
  cursor: string | null;
  pages: Range[];
  page: number;
  restarted: boolean;
};

type Listener = () => void;

const MAX_ENTRIES = MAX_PAGES * PAGE_SIZE;
const IDLE: StepState = { status: "idle", nothingNew: false };
const keyOf = referenceKey;

function append(session: Session, items: ProductRef[], matches: ProductMatch[]): void {
  items.forEach((item, i) => {
    if (session.entries.length >= MAX_ENTRIES || session.seen.has(item.product_id)) return;
    session.seen.add(item.product_id);
    session.entries.push(item);
    session.matches.push(matches[i] ?? { reasons: [] });
  });
}

/** Loaded refs replaced by a batch, shown from page one. */
function startWith(session: Session, batch: Pick<SearchPage, "items" | "matches">): void {
  session.entries = [];
  session.matches = [];
  session.seen = new Set();
  append(session, batch.items, batch.matches);
  session.pages = [{ start: 0, end: Math.min(PAGE_SIZE, session.entries.length) }];
  session.page = 0;
}

function newSession(ref: SearchReference): Session {
  const session: Session = {
    ref,
    entries: [],
    matches: [],
    seen: new Set(),
    cursor: ref.cursor,
    pages: [],
    page: 0,
    restarted: false,
  };
  startWith(session, ref);
  return session;
}

const lastOf = (session: Session): Range => session.pages[session.pages.length - 1]!;

/** Whether another page can be added after the last one. */
function canExtend(session: Session): boolean {
  const last = lastOf(session);
  const empty = last.start === last.end;
  if (session.pages.length >= MAX_PAGES && !empty) return false;
  return session.entries.length > last.end || session.cursor !== null;
}

export class SearchResultsController {
  private state: SearchResultsSnapshot;
  private readonly listeners = new Set<Listener>();
  private readonly sessions = new Map<string, Session>();
  private readonly announced = new Set<string>();
  private selectedKey: string | null = null;
  private open = false;
  private cards: ProductsState = { status: "loading" };
  private step: StepState = IDLE;
  private generation = 0;
  private lookupAbort: AbortController | null = null;
  private stepAbort: AbortController | null = null;
  private stepPromise: Promise<void> | null = null;
  private thread: string | null = null;

  constructor(private readonly deps: ResultsDeps) {
    this.state = this.build();
  }

  subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  snapshot = (): SearchResultsSnapshot => this.state;

  /** The thread the workspace belongs to; null before any is known. */
  get threadId(): string | null {
    return this.thread;
  }

  private emit(): void {
    this.state = this.build();
    this.listeners.forEach((listener) => listener());
  }

  private current(): Session | null {
    return this.selectedKey ? (this.sessions.get(this.selectedKey) ?? null) : null;
  }

  private build(): SearchResultsSnapshot {
    const session = this.current();
    if (!session) {
      return {
        open: this.open,
        selected: null,
        page: 1,
        pageRefs: [],
        pageMatches: [],
        cards: this.cards,
        step: this.step,
        hasPrevious: false,
        hasNext: false,
        end: null,
        restarted: false,
        loaded: 0,
      };
    }
    const range = session.pages[session.page]!;
    const hasNext = session.page + 1 < session.pages.length || canExtend(session);
    const last = lastOf(session);
    const more = session.entries.length > last.end || session.cursor !== null;
    return {
      open: this.open,
      selected: session.ref,
      page: session.page + 1,
      pageRefs: session.entries.slice(range.start, range.end),
      pageMatches: session.matches.slice(range.start, range.end),
      cards: this.cards,
      step: this.step,
      hasPrevious: session.page > 0,
      hasNext,
      end: hasNext ? null : more ? "limit" : "exhausted",
      restarted: session.restarted,
      loaded: session.entries.length,
    };
  }

  private cancelStep(): void {
    this.stepAbort?.abort();
    this.stepAbort = null;
    this.stepPromise = null;
    this.step = IDLE;
  }

  private cancelAll(): void {
    this.cancelStep();
    this.lookupAbort?.abort();
    this.lookupAbort = null;
    this.generation += 1;
  }

  /**
   * Show a search. "new": a search that just finished streaming; it opens by itself on desktop,
   * once (announcing it again, from a repeated effect, does nothing). "button": the shopper asked
   * for it; it opens at its last viewed page.
   */
  select = (ref: SearchReference, source: "new" | "button"): void => {
    const key = keyOf(ref);
    if (source === "new") {
      if (this.announced.has(key)) return;
      this.announced.add(key);
      if (!this.deps.isDesktop()) return;
    }
    if (key === this.selectedKey && this.sessions.has(key)) {
      this.open = true;
      this.emit();
      return;
    }
    this.cancelAll();
    let session = this.sessions.get(key);
    if (session) this.sessions.delete(key);
    else session = newSession(ref);
    this.sessions.set(key, session);
    for (const old of this.sessions.keys()) {
      if (this.sessions.size <= MAX_REFERENCES) break;
      if (old !== key) this.sessions.delete(old);
    }
    this.selectedKey = key;
    this.open = true;
    void this.showPage(session);
  };

  /** Hides the panel; the selected search and its page stay until a reset. */
  close = (): void => {
    if (!this.open) return;
    this.open = false;
    this.emit();
  };

  /** Clears every search: another thread is open, or the account was forgotten. */
  reset = (threadId: string | null): void => {
    this.cancelAll();
    this.sessions.clear();
    this.announced.clear();
    this.selectedKey = null;
    this.open = false;
    this.cards = { status: "loading" };
    this.thread = threadId;
    this.emit();
  };

  previous = (): void => {
    const session = this.current();
    if (!session || session.page === 0) return;
    this.cancelStep();
    session.page -= 1;
    session.restarted = false;
    void this.showPage(session);
  };

  /** The next page: a visited one, or a new one from the loaded refs and, if they run out, the provider. */
  next = (): Promise<void> => {
    if (this.stepPromise) return this.stepPromise;
    const session = this.current();
    if (!session) return Promise.resolve();
    if (session.page + 1 < session.pages.length) {
      session.page += 1;
      session.restarted = false;
      this.step = IDLE;
      return this.showPage(session);
    }
    if (session.ref.fragrances || !canExtend(session)) return Promise.resolve();
    const promise = this.extend(session).finally(() => {
      if (this.stepPromise === promise) this.stepPromise = null;
    });
    this.stepPromise = promise;
    return promise;
  };

  /** Asks again for what failed, for the same page. */
  retry = (): Promise<void> => {
    const session = this.current();
    if (!session) return Promise.resolve();
    if (this.step.status === "error") {
      this.step = IDLE;
      return this.next();
    }
    if (this.cards.status === "error") return this.showPage(session);
    return Promise.resolve();
  };

  private async extend(session: Session): Promise<void> {
    const last = lastOf(session);
    // an empty last page (an empty search or restart) is filled in place
    const replace = last.start === last.end;
    const start = replace ? last.start : last.end;
    const generation = this.generation;
    const abort = new AbortController();
    this.stepAbort = abort;
    const stale = () =>
      abort.signal.aborted || generation !== this.generation || this.current() !== session;
    this.step = { status: "loading" };
    this.emit();
    let batches = 0;
    while (
      session.entries.length < start + PAGE_SIZE &&
      session.entries.length < MAX_ENTRIES &&
      session.cursor !== null &&
      batches < MAX_BATCHES_PER_STEP
    ) {
      batches += 1;
      let result: SearchPageState;
      try {
        result = await this.deps.nextBatch(session.ref, session.cursor, abort.signal);
      } catch {
        result = { status: "error", reason: "failed" };
      }
      if (stale()) return;
      if (result.status === "error") {
        this.stepAbort = null;
        this.step = { status: "error", reason: result.reason };
        this.emit();
        return;
      }
      if (result.status === "stale") {
        startWith(session, result.restart);
        session.cursor = result.restart.nextCursor;
        session.restarted = true;
        this.stepAbort = null;
        this.step = IDLE;
        return this.showPage(session);
      }
      append(session, result.page.items, result.page.matches);
      session.cursor = result.page.nextCursor;
    }
    this.stepAbort = null;
    if (session.entries.length <= start) {
      this.step = { status: "idle", nothingNew: session.cursor !== null };
      this.emit();
      return;
    }
    const range = { start, end: Math.min(start + PAGE_SIZE, session.entries.length) };
    if (replace) session.pages[session.pages.length - 1] = range;
    else session.pages.push(range);
    session.page = session.pages.length - 1;
    session.restarted = false;
    this.step = IDLE;
    return this.showPage(session);
  }

  /** Shows the session's current page and looks up its cards; resolves once they are known. */
  private async showPage(session: Session): Promise<void> {
    this.lookupAbort?.abort();
    this.lookupAbort = null;
    const range = session.pages[session.page]!;
    const refs = session.entries.slice(range.start, range.end);
    // a fragrance reference has no products: nothing to look up
    if (refs.length === 0 || session.ref.fragrances) {
      this.cards = { status: "ready", cards: [] };
      this.emit();
      return;
    }
    const page = session.page;
    const generation = this.generation;
    const abort = new AbortController();
    this.lookupAbort = abort;
    this.cards = { status: "loading" };
    this.emit();
    let state: ProductsState;
    try {
      state = await this.deps.lookup(refs, session.ref.country, abort.signal);
    } catch {
      state = { status: "error", reason: "failed" };
    }
    if (
      abort.signal.aborted ||
      generation !== this.generation ||
      this.current() !== session ||
      session.page !== page
    ) {
      return;
    }
    this.lookupAbort = null;
    this.cards = state;
    this.emit();
  }
}

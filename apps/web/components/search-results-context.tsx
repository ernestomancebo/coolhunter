"use client";

import { useAuiState } from "@assistant-ui/react";
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useSyncExternalStore,
} from "react";
import {
  productsUrl,
  searchPageBody,
  searchPageStateFor,
  searchPagesUrl,
  stateFor,
} from "@/lib/products";
import {
  afterRun,
  type ResultsDeps,
  referenceKey,
  type SearchReference,
  SearchResultsController,
  type SearchResultsSnapshot,
} from "@/lib/search-results-controller";
import { PanelFocus } from "@/lib/search-results-focus";

/** The results panel's element id, for the reference buttons' aria-controls. */
export const RESULTS_PANEL_ID = "search-results-panel";

/** At this width and above the panel sits beside the chat; below it is a full-screen view. */
export const DESKTOP_QUERY = "(min-width: 1024px)";

const desktopNow = (): boolean =>
  typeof window !== "undefined" && window.matchMedia(DESKTOP_QUERY).matches;

function subscribeDesktop(listener: () => void): () => void {
  const media = window.matchMedia(DESKTOP_QUERY);
  media.addEventListener("change", listener);
  return () => media.removeEventListener("change", listener);
}

/** Whether the viewport is wide enough for the side-by-side workspace; false on the server. */
export function useIsDesktop(): boolean {
  return useSyncExternalStore(subscribeDesktop, desktopNow, () => false);
}

/** The real endpoints: the product lookup for card details, the signed-in search pages route. */
const browserDeps: ResultsDeps = {
  lookup: async (refs, country, signal) => {
    const response = await fetch(productsUrl({ country, items: refs }), { signal });
    const body = response.status === 200 ? await response.json() : null;
    return stateFor(response.status, body, refs);
  },
  nextBatch: async (ref, cursor, signal) => {
    if (!ref.conversationId) return { status: "error", reason: "unavailable" };
    const response = await fetch(searchPagesUrl(ref.conversationId, ref.searchId), {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: searchPageBody(cursor),
      signal,
    });
    const body = await response.json().catch(() => null);
    return searchPageStateFor(response.status, body);
  },
  isDesktop: desktopNow,
};

type SearchResults = {
  controller: SearchResultsController;
  snapshot: SearchResultsSnapshot;
  /** Focus bookkeeping: one instance for the workspace's life, so its identity never changes. */
  focus: PanelFocus;
  /** The shopper asked for a search: open it and move focus into the panel. */
  openFrom(ref: SearchReference, opener: HTMLElement | null): void;
  /**
   * Close the panel. When focus was inside it, focus goes back to the button that opened the
   * search shown, or to the composer when the panel opened by itself.
   */
  close(): void;
};

const SearchResultsContext = createContext<SearchResults | null>(null);

export function useSearchResults(): SearchResults {
  const value = useContext(SearchResultsContext);
  if (!value) throw new Error("useSearchResults needs a SearchResultsProvider");
  return value;
}

/** The chat's message input, marked in the composer. */
const composerInput = (): HTMLElement | null =>
  document.querySelector<HTMLElement>("[data-composer-input]");

/**
 * Announces each search a run just produced, once, when the run ends in the same thread; a
 * thread loaded from history never runs, so its searches stay closed. A forget-me answer
 * (a data-profile part flagged `forgotten`) clears the workspace; an empty profile alone does not.
 */
function useNewSearches(controller: SearchResultsController, threadId: string): void {
  const isRunning = useAuiState((s) => s.thread.isRunning);
  const remoteId = useAuiState((s) => s.threadListItem.remoteId ?? null);
  const last = useAuiState((s) => s.thread.messages.at(-1));
  const before = useRef({ threadId, running: isRunning });

  useEffect(() => {
    const was = before.current;
    before.current = { threadId, running: isRunning };
    if (isRunning || !was.running || was.threadId !== threadId) return;
    if (!last || last.role !== "assistant") return;
    const outcome = afterRun(last.content, last.id, remoteId);
    if (outcome.forgotten) {
      controller.reset(threadId);
      return;
    }
    for (const ref of outcome.searches) controller.select(ref, "new");
  }, [controller, isRunning, last, remoteId, threadId]);
}

/** The results workspace for the open thread: one controller, cleared when the thread changes. */
export function SearchResultsProvider({ children }: { children: ReactNode }) {
  const controller = useMemo(() => new SearchResultsController(browserDeps), []);
  const focus = useMemo(() => new PanelFocus<HTMLElement>(composerInput), []);
  const snapshot = useSyncExternalStore(
    controller.subscribe,
    controller.snapshot,
    controller.snapshot,
  );
  const threadId = useAuiState((s) => s.threads.mainThreadId);

  useEffect(() => {
    if (controller.threadId !== threadId) controller.reset(threadId);
  }, [controller, threadId]);

  useNewSearches(controller, threadId);

  const openFrom = useCallback(
    (ref: SearchReference, opener: HTMLElement | null) => {
      focus.opened(opener, referenceKey(ref));
      controller.select(ref, "button");
    },
    [controller, focus],
  );

  const close = useCallback(() => {
    const active = document.activeElement;
    const inside = active instanceof HTMLElement && active.closest("[data-results-panel]") !== null;
    const shown = controller.snapshot().selected;
    controller.close();
    if (inside)
      focus.returnTarget(shown ? referenceKey(shown) : null)?.focus({ preventScroll: true });
  }, [controller, focus]);

  const value = useMemo<SearchResults>(
    () => ({ controller, snapshot, focus, openFrom, close }),
    [controller, snapshot, focus, openFrom, close],
  );

  return <SearchResultsContext.Provider value={value}>{children}</SearchResultsContext.Provider>;
}

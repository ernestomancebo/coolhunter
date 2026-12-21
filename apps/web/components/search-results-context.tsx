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
  parseProductsPart,
  productsUrl,
  searchPageBody,
  searchPageStateFor,
  searchPagesUrl,
  stateFor,
} from "@/lib/products";
import {
  type ResultsDeps,
  type SearchReference,
  SearchResultsController,
  type SearchResultsSnapshot,
  toReference,
} from "@/lib/search-results-controller";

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
  /** The shopper asked for a search: open it and move focus into the panel. */
  openFrom(ref: SearchReference, opener: HTMLElement | null): void;
  /** Close the panel; focus goes back to the button that opened it when focus was inside. */
  close(): void;
  /** Read once by the panel after an explicit open: whether to move focus into it. */
  takeFocusRequest(): boolean;
  /** The button that last opened the panel, for focus restoration. */
  opener(): HTMLElement | null;
};

const SearchResultsContext = createContext<SearchResults | null>(null);

export function useSearchResults(): SearchResults {
  const value = useContext(SearchResultsContext);
  if (!value) throw new Error("useSearchResults needs a SearchResultsProvider");
  return value;
}

/**
 * Announces each search a run just produced, once, when the run ends in the same thread; a
 * thread loaded from history never runs, so its searches stay closed. A forget-me answer
 * (a data-profile part with an empty summary) clears the workspace.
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
    for (const part of last.content) {
      if (part.type !== "data") continue;
      if (part.name === "products") {
        const parsed = parseProductsPart(part.data);
        if (parsed) controller.select(toReference(parsed, remoteId, last.id), "new");
      } else if (part.name === "profile") {
        const summary = (part.data as { summary?: unknown } | null)?.summary;
        if (summary === "") controller.reset(threadId);
      }
    }
  }, [controller, isRunning, last, remoteId, threadId]);
}

/** The results workspace for the open thread: one controller, cleared when the thread changes. */
export function SearchResultsProvider({ children }: { children: ReactNode }) {
  const controller = useMemo(() => new SearchResultsController(browserDeps), []);
  const snapshot = useSyncExternalStore(
    controller.subscribe,
    controller.snapshot,
    controller.snapshot,
  );
  const threadId = useAuiState((s) => s.threads.mainThreadId);
  const openerRef = useRef<HTMLElement | null>(null);
  const focusRequest = useRef(false);

  useEffect(() => {
    if (controller.threadId !== threadId) controller.reset(threadId);
  }, [controller, threadId]);

  useNewSearches(controller, threadId);

  const openFrom = useCallback(
    (ref: SearchReference, opener: HTMLElement | null) => {
      openerRef.current = opener;
      focusRequest.current = true;
      controller.select(ref, "button");
    },
    [controller],
  );

  const close = useCallback(() => {
    const active = document.activeElement;
    const inside = active instanceof HTMLElement && active.closest("[data-results-panel]") !== null;
    controller.close();
    const opener = openerRef.current;
    if (inside && opener?.isConnected) opener.focus({ preventScroll: true });
  }, [controller]);

  const value = useMemo<SearchResults>(
    () => ({
      controller,
      snapshot,
      openFrom,
      close,
      takeFocusRequest: () => {
        const asked = focusRequest.current;
        focusRequest.current = false;
        return asked;
      },
      opener: () => openerRef.current,
    }),
    [controller, snapshot, openFrom, close],
  );

  return <SearchResultsContext.Provider value={value}>{children}</SearchResultsContext.Provider>;
}

"use client";

import { AnimatePresence, motion } from "motion/react";
import { type ReactNode, type RefObject, useEffect, useId, useRef } from "react";
import { wrapFocus } from "@/lib/focus-trap";
import { type FragrancesPartData } from "@/lib/fragrances";
import { transitions, variants } from "@/lib/motion";
import { filterSummary, type ProductCard, type ProductMatch } from "@/lib/products";
import { referenceKey, type SearchResultsSnapshot } from "@/lib/search-results-controller";
import { FragranceCompareView } from "./fragrance-compare";
import { FragranceResultsView, useFragranceDetails } from "./fragrance-results";
import { RESULTS_PANEL_ID, useIsDesktop, useSearchResults } from "./search-results-context";
import { Button, buttonClass } from "./ui/button";
import { Chip } from "./ui/chip";
import { ResultCard } from "./ui/result-card";

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

function Notice({ children, onRetry }: { children: ReactNode; onRetry?: () => void }) {
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-tile bg-raised px-4 py-3 text-sm text-muted">
      <p>{children}</p>
      {onRetry && (
        <Button size="sm" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}

function Card({
  card,
  match,
  index,
}: {
  card: ProductCard;
  match: ProductMatch | undefined;
  index: number;
}) {
  if (card.kind === "gone") {
    return (
      <li className="rounded-card border border-line p-4 text-sm text-muted">
        No longer available
      </li>
    );
  }
  const stock = card.available === null ? null : card.available ? "In stock" : "Out of stock";
  const details = [card.size ? `Size ${card.size}` : null, stock].filter(Boolean).join(" · ");
  return (
    <ResultCard
      index={index}
      eyebrow={card.seller}
      title={card.title}
      reasons={match?.reasons ?? []}
      media={
        card.imageUrl ? (
          // eslint-disable-next-line @next/next/no-img-element -- Shopify CDN hosts are not configured for next/image
          <img
            src={card.imageUrl}
            alt={card.title}
            loading="lazy"
            className="size-full object-cover"
          />
        ) : undefined
      }
      action={
        <a
          href={card.url}
          target="_blank"
          rel="noopener noreferrer"
          className={`${buttonClass("secondary", "sm")} w-full`}
        >
          Open in shop
        </a>
      }
    >
      {card.price && <p className="text-base">{card.price}</p>}
      {details && <p className="text-xs text-muted">{details}</p>}
    </ResultCard>
  );
}

function Products({ snapshot, onRetry }: { snapshot: SearchResultsSnapshot; onRetry(): void }) {
  const { cards, pageRefs, pageMatches, page } = snapshot;
  if (cards.status === "loading") {
    return (
      <div aria-busy="true">
        <p className="sr-only">Loading products…</p>
        <ul aria-hidden="true" className="grid grid-cols-2 gap-4 xl:grid-cols-3">
          {pageRefs.map((ref) => (
            <li
              key={ref.product_id}
              className="aspect-[3/4] animate-pulse rounded-card bg-raised motion-reduce:animate-none"
            />
          ))}
        </ul>
      </div>
    );
  }
  if (cards.status === "error") {
    if (cards.reason === "unavailable") {
      return <Notice>These products aren&apos;t available any more.</Notice>;
    }
    if (cards.reason === "busy") {
      return <Notice onRetry={onRetry}>Search providers are busy, try again in a moment.</Notice>;
    }
    return <Notice onRetry={onRetry}>Couldn&apos;t load these products.</Notice>;
  }
  if (cards.cards.length === 0) {
    return snapshot.hasNext ? (
      <Notice>No products on this page yet. Press Next to keep looking.</Notice>
    ) : (
      <Notice>No products matched this search. Try changing what you asked for in the chat.</Notice>
    );
  }
  return (
    <ul aria-label="Products" className="grid grid-cols-2 gap-4 xl:grid-cols-3">
      {cards.cards.map((card, index) => (
        <Card
          key={`${page}:${pageRefs[index]?.product_id ?? index}`}
          card={card}
          match={pageMatches[index]}
          index={index}
        />
      ))}
    </ul>
  );
}

function StepNotice({ snapshot, onRetry }: { snapshot: SearchResultsSnapshot; onRetry(): void }) {
  const { step, end } = snapshot;
  if (step.status === "loading") return <Notice>Loading more products…</Notice>;
  if (step.status === "error") {
    if (step.reason === "unavailable") {
      return <Notice>This search can&apos;t be continued any more.</Notice>;
    }
    if (step.reason === "busy") {
      return <Notice onRetry={onRetry}>Search providers are busy, try again in a moment.</Notice>;
    }
    return <Notice onRetry={onRetry}>Couldn&apos;t load more products.</Notice>;
  }
  if (step.nothingNew) {
    return <Notice>No new products in that batch yet. Press Next to keep looking.</Notice>;
  }
  if (end === "limit") {
    return (
      <Notice>That&apos;s as far as this view goes. Refine the search in the chat for more.</Notice>
    );
  }
  if (end === "exhausted" && snapshot.loaded > 0) {
    return <Notice>That&apos;s everything this search found.</Notice>;
  }
  return null;
}

const sentence = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1);

/** The panel title is always a sentence, whatever the search was typed as. */
function PanelHeader({
  title,
  titleId,
  headingRef,
  onClose,
}: {
  title: string;
  titleId: string;
  headingRef?: RefObject<HTMLHeadingElement | null>;
  onClose(): void;
}) {
  return (
    <header className="flex items-start justify-between gap-4">
      <h2
        id={titleId}
        ref={headingRef}
        tabIndex={-1}
        className="text-xl font-semibold outline-none"
      >
        {sentence(title)}
      </h2>
      <Button size="sm" aria-label="Close results" onClick={onClose}>
        Close
      </Button>
    </header>
  );
}

/** A fragrance reference in the panel shell: header, criteria, then the cards (or the compare view). */
function FragranceReferenceView({
  part,
  title,
  titleId,
  headingRef,
  onClose,
}: {
  part: FragrancesPartData;
  title: string;
  titleId: string;
  headingRef?: RefObject<HTMLHeadingElement | null>;
  onClose(): void;
}) {
  const details = useFragranceDetails(part);
  return (
    <div className="flex min-h-full flex-col gap-4 p-6">
      <PanelHeader title={title} titleId={titleId} headingRef={headingRef} onClose={onClose} />
      <p aria-live="polite" className="sr-only">
        {details === "loading"
          ? "Loading fragrance details"
          : details === null
            ? "Details are not available right now"
            : "Fragrance details loaded"}
      </p>
      {part.kind === "compare" && <FragranceCompareView part={part} details={details} />}
      {part.kind === "results" && (
        <>
          {part.tasteUsed.length > 0 && (
            <ul aria-label="Search criteria" className="flex flex-wrap gap-2">
              {part.tasteUsed.map((term) => (
                <li key={term} className="max-w-full">
                  <Chip>{term}</Chip>
                </li>
              ))}
            </ul>
          )}
          <FragranceResultsView part={part} details={details} />
        </>
      )}
    </div>
  );
}

/** The panel's content for one snapshot: header, criteria, products, states and paging. */
export function ResultsView({
  snapshot,
  titleId,
  headingRef,
  onNext,
  onPrevious,
  onRetry,
  onClose,
}: {
  snapshot: SearchResultsSnapshot;
  titleId: string;
  headingRef?: RefObject<HTMLHeadingElement | null>;
  onNext(): void;
  onPrevious(): void;
  onRetry(): void;
  onClose(): void;
}) {
  const ref = snapshot.selected;
  if (!ref) return null;
  if (ref.fragrances) {
    return (
      <FragranceReferenceView
        part={ref.fragrances}
        title={ref.title}
        titleId={titleId}
        headingRef={headingRef}
        onClose={onClose}
      />
    );
  }
  const shown = snapshot.cards.status === "ready" ? snapshot.cards.cards.length : 0;
  return (
    <div className="flex min-h-full flex-col gap-4 p-6">
      <PanelHeader title={ref.title} titleId={titleId} headingRef={headingRef} onClose={onClose} />
      <ul aria-label="Search criteria" className="flex flex-wrap gap-2">
        {filterSummary(ref.filters).map((label) => (
          <li key={label} className="max-w-full">
            <Chip>{label}</Chip>
          </li>
        ))}
      </ul>
      {snapshot.restarted && (
        <Notice>
          The catalog changed since this search, so it started over from the first page.
        </Notice>
      )}
      <Products snapshot={snapshot} onRetry={onRetry} />
      <StepNotice snapshot={snapshot} onRetry={onRetry} />
      <nav
        aria-label="Result pages"
        className="mt-auto flex items-center justify-between gap-4 border-t border-line pt-4 text-sm"
      >
        <Button size="sm" onClick={onPrevious} disabled={!snapshot.hasPrevious}>
          Previous
        </Button>
        <p aria-live="polite" className="text-center text-muted">
          <span className="font-medium text-fg">Page {snapshot.page}</span>
          {shown > 0 && <span> · {shown === 1 ? "1 product" : `${shown} products`} shown</span>}
          {snapshot.loaded > 0 && <span> · {snapshot.loaded} products loaded</span>}
        </p>
        <Button
          size="sm"
          onClick={onNext}
          disabled={!snapshot.hasNext || snapshot.step.status === "loading"}
        >
          Next
        </Button>
      </nav>
    </div>
  );
}

/** Beside the chat: opening by itself leaves focus where it is; an explicit open moves it here. */
function DesktopPane({
  children,
  headingRef,
}: {
  children: ReactNode;
  headingRef: RefObject<HTMLHeadingElement | null>;
}) {
  const { close, focus, snapshot } = useSearchResults();
  // A button press sets the request just before its select, which always publishes a new
  // snapshot (reopening the search already shown included), so the request is consumed here at
  // once and never left over for a later automatic open.
  useEffect(() => {
    if (focus.takeRequest()) headingRef.current?.focus({ preventScroll: true });
  }, [snapshot, focus, headingRef]);
  return (
    <motion.aside
      id={RESULTS_PANEL_ID}
      data-results-panel=""
      aria-label="Search results"
      variants={variants.panel}
      initial="closed"
      animate="open"
      exit="closed"
      transition={transitions.panel}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          close();
        }
      }}
      className="h-full shrink-0 overflow-hidden border-l border-line"
    >
      <div className="h-full w-[26rem] overflow-y-auto xl:w-[36rem]">{children}</div>
    </motion.aside>
  );
}

/** Over the chat on small screens: a modal view with Escape, a focus trap and focus restoration. */
function MobileSheet({ children, titleId }: { children: ReactNode; titleId: string }) {
  const { close, focus, controller } = useSearchResults();
  const panel = useRef<HTMLDivElement>(null);
  const closeRef = useRef(close);
  useEffect(() => {
    closeRef.current = close;
  });

  // Runs once per opening: `focus` and `controller` live as long as the workspace, so a new
  // snapshot (a Next press, a lookup settling) never re-runs it and never moves focus.
  useEffect(() => {
    focus.takeRequest();
    const node = panel.current;
    const controls = () => Array.from(node?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? []);
    (controls()[0] ?? node)?.focus({ preventScroll: true });
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeRef.current();
      } else if (event.key === "Tab") {
        const items = controls();
        const target = wrapFocus(
          items.indexOf(document.activeElement as HTMLElement),
          items.length,
          event.shiftKey,
        );
        if (target !== null) {
          event.preventDefault();
          items[target]?.focus();
        } else if (items.length === 0) {
          event.preventDefault();
        }
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      const active = document.activeElement;
      const lost = !active || active === document.body || node?.contains(active) === true;
      if (!lost) return;
      const shown = controller.snapshot().selected;
      focus.returnTarget(shown ? referenceKey(shown) : null)?.focus({ preventScroll: true });
    };
  }, [focus, controller]);

  return (
    <motion.div
      ref={panel}
      id={RESULTS_PANEL_ID}
      data-results-panel=""
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      tabIndex={-1}
      variants={variants.sheet}
      initial="closed"
      animate="open"
      exit="closed"
      transition={transitions.panel}
      className="fixed inset-0 z-50 overflow-y-auto bg-bg text-fg outline-none"
    >
      {children}
    </motion.div>
  );
}

/**
 * The results workspace: a pane beside the chat on desktop, a full-screen view on mobile.
 * Data is fetched by the controller as soon as a page is chosen; nothing waits for an animation.
 */
export function SearchResultsPanel() {
  const { controller, snapshot, close } = useSearchResults();
  const desktop = useIsDesktop();
  const titleId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const visible = snapshot.open && snapshot.selected !== null;
  const content = (
    <ResultsView
      snapshot={snapshot}
      titleId={titleId}
      headingRef={headingRef}
      onNext={() => void controller.next()}
      onPrevious={controller.previous}
      onRetry={() => void controller.retry()}
      onClose={close}
    />
  );
  return (
    <AnimatePresence initial={false}>
      {visible &&
        (desktop ? (
          <DesktopPane key="pane" headingRef={headingRef}>
            {content}
          </DesktopPane>
        ) : (
          <MobileSheet key="sheet" titleId={titleId}>
            {content}
          </MobileSheet>
        ))}
    </AnimatePresence>
  );
}

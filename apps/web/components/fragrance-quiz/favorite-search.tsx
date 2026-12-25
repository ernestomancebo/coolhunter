"use client";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef } from "react";
import { Button, buttonClass } from "@/components/ui/button";
import { transitions } from "@/lib/motion";
import { revealInView } from "@/lib/smooth-scroll";
import { CheckCircle, Plus } from "@/components/profile/icons";
import type { FragranceQuizController, FragranceState } from "@/lib/fragrance-quiz-controller";
import { DATA_CREDIT, DATA_CREDIT_URL } from "@/lib/fragrance-quiz";
import { PerfumeIcon } from "./fragrance-icons";

export function FragranceCredit() {
  return (
    <a
      className="text-xs text-muted underline"
      href={DATA_CREDIT_URL}
      target="_blank"
      rel="noreferrer"
    >
      {DATA_CREDIT}
    </a>
  );
}
export function FavoriteSearch({
  controller,
  state,
}: {
  controller: FragranceQuizController;
  state: FragranceState;
}) {
  const full = state.answers.favourites.length >= 3;
  const input = useRef<HTMLInputElement>(null);
  const removeButtons = useRef<(HTMLButtonElement | null)[]>([]);
  const removedAt = useRef<number | null>(null);
  // Focus without the browser's instant jump, then ease the page to it (the search box is above a long
  // result list, so a plain focus() snaps from the list to the top).
  const settleOn = (el: HTMLElement | null | undefined) => {
    if (!el) return;
    el.focus({ preventScroll: true });
    revealInView(el, 24);
  };
  const count = state.answers.favourites.length;
  // Restore focus once the removed row is gone, so keyboard users keep their place.
  // biome-ignore lint/correctness/useExhaustiveDependencies: runs when the list length changes
  useEffect(() => {
    const index = removedAt.current;
    if (index === null) return;
    removedAt.current = null;
    const next = removeButtons.current[Math.min(index, count - 1)];
    settleOn(count > 0 && next ? next : input.current);
  }, [count]);
  const resultStatus = state.searching
    ? ""
    : state.searched && !state.searchError
      ? state.searchResults.length
        ? `${state.searchResults.length} ${state.searchResults.length === 1 ? "result" : "results"}`
        : "No results"
      : "";
  return (
    <div className="w-full space-y-4">
      <p role="status" className="text-center text-sm font-medium text-muted">
        {count} of 3 selected{full ? ". Remove one to add another." : ""}
      </p>
      <div className="flex gap-2">
        <input
          ref={input}
          type="search"
          value={state.query}
          maxLength={120}
          aria-label="Search fragrances"
          placeholder="Search brand or perfume…"
          onChange={(event) => controller.search(event.target.value)}
          className="min-h-11 min-w-0 flex-1 rounded-tile border border-line-strong bg-surface px-3 text-sm text-fg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg"
        />
        <button
          type="button"
          disabled={full || state.query.trim().length < 2}
          onClick={() => {
            controller.addCustomFavorite();
            settleOn(input.current);
          }}
          className={buttonClass("secondary", "sm")}
        >
          Add name
        </button>
      </div>
      {state.answers.favourites.length > 0 && (
        <ul aria-label="Selected fragrances" className="space-y-2">
          <AnimatePresence initial={false}>
            {state.answers.favourites.map((favorite, i) => (
              <motion.li
                key={favorite.provider_id ?? favorite.label}
                layout
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: "auto" }}
                exit={{ opacity: 0, height: 0 }}
                transition={transitions.row}
                className="overflow-hidden"
              >
                <div className="flex items-center gap-3 rounded-tile border border-line p-3">
                  <PerfumeIcon className="size-8 shrink-0" />
                  <div className="min-w-0 flex-1">
                    <p className="font-medium break-words">{favorite.label}</p>
                    {!favorite.provider_id && <p className="text-xs text-muted">Unverified name</p>}
                  </div>
                  <Button
                    ref={(node) => {
                      removeButtons.current[i] = node;
                    }}
                    aria-label={`Remove ${favorite.label}`}
                    variant="quiet"
                    size="sm"
                    onClick={() => {
                      removedAt.current = i;
                      controller.removeFavorite(i);
                    }}
                  >
                    Remove
                  </Button>
                </div>
              </motion.li>
            ))}
          </AnimatePresence>
        </ul>
      )}
      {count > 0 && (state.searching || state.searched || state.searchResults.length > 0) && (
        <hr className="mx-auto w-3/4 border-line" />
      )}
      {state.searching && (
        <div role="status" className="space-y-2">
          <span className="sr-only">Searching fragrances…</span>
          {[0, 1, 2].map((n) => (
            <div
              key={n}
              aria-hidden="true"
              className="h-[4.25rem] rounded-tile bg-raised motion-safe:animate-pulse"
            />
          ))}
        </div>
      )}
      {state.searchError && (
        <div className="space-y-1">
          <p role="alert" className="text-sm">
            {state.searchError}
          </p>
          <Button size="sm" onClick={controller.retrySearch}>
            Try again
          </Button>
        </div>
      )}
      {state.searched && !state.searchError && state.searchResults.length === 0 && (
        <p className="text-sm text-muted">No fragrances found. Add the name if you know it.</p>
      )}
      <p role="status" className="sr-only">
        {resultStatus}
      </p>
      <ul aria-label="Search results" className="space-y-2">
        {state.searchResults.map((perfume) => {
          const selected = state.answers.favourites.some((f) => f.provider_id === perfume.id);
          return (
            <motion.li
              key={perfume.id}
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              transition={transitions.step}
            >
              <motion.button
                type="button"
                whileTap={selected || full ? undefined : { scale: 0.98 }}
                disabled={selected || full}
                onClick={() => {
                  controller.selectFavorite(perfume);
                  settleOn(input.current);
                }}
                className="group flex min-h-11 w-full items-center gap-3 rounded-tile border border-line p-3 text-left hover:border-fg hover:bg-raised focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg disabled:opacity-50"
              >
                <PerfumeIcon className="size-10 shrink-0" />
                <span className="flex-1">
                  <span className="block text-xs text-muted">{perfume.house}</span>
                  <span className="block font-medium">{perfume.name}</span>
                  {perfume.concentration && (
                    <span className="block text-sm">{perfume.concentration}</span>
                  )}
                </span>
                <AnimatePresence mode="wait" initial={false}>
                  <motion.span
                    key={selected ? "added" : "add"}
                    initial={{ opacity: 0, scale: 0.7 }}
                    animate={{ opacity: 1, scale: 1 }}
                    exit={{ opacity: 0, scale: 0.7 }}
                    transition={transitions.step}
                    className={
                      selected
                        ? "flex shrink-0 items-center gap-1 text-xs font-medium text-match"
                        : "flex shrink-0 items-center gap-1 rounded-tile border border-line-strong px-2.5 py-1 text-xs font-medium text-fg transition-colors group-hover:border-fg group-hover:bg-fg group-hover:text-bg group-disabled:border-transparent group-disabled:bg-transparent group-disabled:text-muted"
                    }
                  >
                    {selected ? (
                      <>
                        <CheckCircle aria-hidden="true" className="size-4" />
                        Added
                      </>
                    ) : (
                      <>
                        <Plus aria-hidden="true" className="size-3.5" />
                        {full ? "Full" : "Add"}
                      </>
                    )}
                  </motion.span>
                </AnimatePresence>
              </motion.button>
            </motion.li>
          );
        })}
      </ul>
      {(state.searchResults.length > 0 || state.answers.favourites.some((f) => f.provider_id)) && (
        <FragranceCredit />
      )}
      <p className="text-xs text-muted">Search terms are sent to 10ML to find fragrances.</p>
    </div>
  );
}

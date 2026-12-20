"use client";
import { useEffect, useRef } from "react";
import type { FragranceQuizController, FragranceState } from "@/lib/fragrance-quiz-controller";
import { DATA_CREDIT, DATA_CREDIT_URL } from "@/lib/fragrance-quiz";
import { PerfumeIcon } from "./fragrance-icons";

export function FragranceCredit() {
  return (
    <a
      className="text-xs text-neutral-600 underline dark:text-neutral-400"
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
  const count = state.answers.favourites.length;
  // Restore focus once the removed row is gone, so keyboard users keep their place.
  // biome-ignore lint/correctness/useExhaustiveDependencies: runs when the list length changes
  useEffect(() => {
    const index = removedAt.current;
    if (index === null) return;
    removedAt.current = null;
    const next = removeButtons.current[Math.min(index, count - 1)];
    (count > 0 && next ? next : input.current)?.focus();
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
      <p
        role="status"
        className="text-center text-sm font-medium text-neutral-600 dark:text-neutral-300"
      >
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
          className="min-w-0 flex-1 rounded-xl border border-neutral-400 bg-white px-3 py-2 dark:border-neutral-600 dark:bg-neutral-900 dark:text-neutral-100"
        />
        <button
          type="button"
          disabled={full || state.query.trim().length < 2}
          onClick={() => {
            controller.addCustomFavorite();
            input.current?.focus();
          }}
          className="rounded-xl border border-neutral-400 px-3 text-sm disabled:opacity-40 dark:border-neutral-600"
        >
          Add name
        </button>
      </div>
      {state.answers.favourites.length > 0 && (
        <ul aria-label="Selected fragrances" className="space-y-2">
          {state.answers.favourites.map((favorite, i) => (
            <li
              key={favorite.provider_id ?? favorite.label}
              className="flex items-center gap-3 rounded-xl border border-neutral-300 p-3 dark:border-neutral-700"
            >
              <PerfumeIcon className="size-8 shrink-0" />
              <div className="min-w-0 flex-1">
                <p className="font-medium break-words">{favorite.label}</p>
                {!favorite.provider_id && (
                  <p className="text-xs text-neutral-600 dark:text-neutral-400">Unverified name</p>
                )}
              </div>
              <button
                ref={(node) => {
                  removeButtons.current[i] = node;
                }}
                aria-label={`Remove ${favorite.label}`}
                type="button"
                onClick={() => {
                  removedAt.current = i;
                  controller.removeFavorite(i);
                }}
                className="text-sm underline"
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      {count > 0 && (state.searching || state.searched || state.searchResults.length > 0) && (
        <hr className="mx-auto w-3/4 border-neutral-200 dark:border-neutral-800" />
      )}
      {state.searching && (
        <p role="status" className="text-sm">
          Searching fragrances…
        </p>
      )}
      {state.searchError && (
        <div className="space-y-1">
          <p role="alert" className="text-sm">
            {state.searchError}
          </p>
          <button type="button" onClick={controller.retrySearch} className="text-sm underline">
            Try again
          </button>
        </div>
      )}
      {state.searched && !state.searchError && state.searchResults.length === 0 && (
        <p className="text-sm text-neutral-600 dark:text-neutral-400">
          No fragrances found. Add the name if you know it.
        </p>
      )}
      <p role="status" className="sr-only">
        {resultStatus}
      </p>
      <ul aria-label="Search results" className="space-y-2">
        {state.searchResults.map((perfume) => {
          const selected = state.answers.favourites.some((f) => f.provider_id === perfume.id);
          return (
            <li key={perfume.id}>
              <button
                type="button"
                disabled={selected || full}
                onClick={() => {
                  controller.selectFavorite(perfume);
                  input.current?.focus();
                }}
                className="flex w-full items-center gap-3 rounded-xl border border-neutral-300 p-3 text-left hover:border-neutral-600 disabled:opacity-50 dark:border-neutral-700"
              >
                <PerfumeIcon className="size-10 shrink-0" />
                <span className="flex-1">
                  <span className="block text-xs text-neutral-600 dark:text-neutral-400">
                    {perfume.house}
                  </span>
                  <span className="block font-medium">{perfume.name}</span>
                  {perfume.concentration && (
                    <span className="block text-sm">{perfume.concentration}</span>
                  )}
                </span>
                <span className="text-sm">{selected ? "Selected" : "Add"}</span>
              </button>
            </li>
          );
        })}
      </ul>
      {(state.searchResults.length > 0 || state.answers.favourites.some((f) => f.provider_id)) && (
        <FragranceCredit />
      )}
      <p className="text-xs text-neutral-600 dark:text-neutral-400">
        Search terms are sent to 10ML to find fragrances.
      </p>
    </div>
  );
}

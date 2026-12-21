"use client";

import { type FormEvent, useId, useState } from "react";
import {
  CLOTHING_CATEGORIES,
  type ClothingCategory,
  type ClothingPolarity,
  type ClothingPreferenceChange,
  type ClothingPreferences,
  type ShoppingDepartment,
} from "@/lib/profile";
import {
  CATEGORY_LABELS,
  type ClothingTag,
  clothingGroups,
  DEPARTMENT_LABELS,
} from "@/lib/profile-summary";

const BUTTON =
  "rounded-xl border border-neutral-700 px-4 py-2 text-sm font-medium text-neutral-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 dark:border-neutral-300 dark:text-neutral-100 dark:focus-visible:outline-neutral-100";
const FIELD =
  "rounded-xl border border-neutral-300 bg-white px-3 py-2 text-sm text-neutral-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-100 dark:focus-visible:outline-neutral-100";

const DEPARTMENTS: ShoppingDepartment[] = ["womens", "mens", "unisex", "any"];
const POLARITY_LABELS: Record<ClothingPolarity, string> = {
  like: "Like",
  avoid: "Avoid",
  exclude: "Never show",
};

/** Removable tags under a label; nothing when empty. */
function TagGroup({
  label,
  tags,
  onRemove,
}: {
  label: string;
  tags: ClothingTag[];
  onRemove(tag: ClothingTag): void;
}) {
  const labelId = useId();
  if (tags.length === 0) return null;
  return (
    <div className="flex flex-col gap-1.5">
      <h3
        id={labelId}
        className="text-xs font-semibold tracking-wide text-neutral-600 uppercase dark:text-neutral-400"
      >
        {label}
      </h3>
      <ul aria-labelledby={labelId} className="flex flex-wrap gap-2">
        {tags.map((tag) => (
          <li
            key={`${tag.category}:${tag.value}`}
            className="flex items-center gap-1.5 rounded-full border border-neutral-400 py-0.5 pr-1 pl-2.5 text-xs text-neutral-800 dark:border-neutral-500 dark:text-neutral-200"
          >
            <span>
              <span className="text-neutral-600 dark:text-neutral-400">
                {CATEGORY_LABELS[tag.category]}:{" "}
              </span>
              {tag.label}
            </span>
            <button
              type="button"
              aria-label={`Remove ${CATEGORY_LABELS[tag.category].toLowerCase()} ${tag.label}`}
              onClick={() => onRemove(tag)}
              className="flex size-5 items-center justify-center rounded-full hover:bg-neutral-200 focus-visible:outline-2 focus-visible:outline-neutral-900 dark:hover:bg-neutral-800 dark:focus-visible:outline-neutral-100"
            >
              <span aria-hidden="true">×</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Adds a choice, or changes the polarity of one already there (the same category and value). */
function AddChoice({
  onAdd,
}: {
  onAdd(choice: { category: ClothingCategory; value: string; polarity: ClothingPolarity }): void;
}) {
  const id = useId();
  const [category, setCategory] = useState<ClothingCategory>("colour");
  const [polarity, setPolarity] = useState<ClothingPolarity>("like");
  const [value, setValue] = useState("");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const trimmed = value.trim();
    if (!trimmed) return;
    onAdd({ category, value: trimmed, polarity });
    setValue("");
  };
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-2">
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-category`} className="text-xs font-medium">
          Type
        </label>
        <select
          id={`${id}-category`}
          value={category}
          onChange={(e) => setCategory(e.target.value as ClothingCategory)}
          className={FIELD}
        >
          {CLOTHING_CATEGORIES.map((c) => (
            <option key={c} value={c}>
              {CATEGORY_LABELS[c]}
            </option>
          ))}
        </select>
      </div>
      <div className="flex min-w-32 flex-1 flex-col gap-1">
        <label htmlFor={`${id}-value`} className="text-xs font-medium">
          Preference
        </label>
        <input
          id={`${id}-value`}
          type="text"
          maxLength={120}
          autoComplete="off"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          className={FIELD}
        />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-polarity`} className="text-xs font-medium">
          How you feel
        </label>
        <select
          id={`${id}-polarity`}
          value={polarity}
          onChange={(e) => setPolarity(e.target.value as ClothingPolarity)}
          className={FIELD}
        >
          {(Object.keys(POLARITY_LABELS) as ClothingPolarity[]).map((p) => (
            <option key={p} value={p}>
              {POLARITY_LABELS[p]}
            </option>
          ))}
        </select>
      </div>
      <button
        type="submit"
        disabled={value.trim() === ""}
        className={`${BUTTON} disabled:opacity-40`}
      >
        Add or update
      </button>
    </form>
  );
}

/**
 * The shopper's stated clothing preferences: a shopping department, and tags that can be added, changed
 * and removed one by one. Every edit is a delta; clearing is confirmed first and leaves My Style alone.
 */
export function ClothingPreferencesEditor({
  value,
  onChange,
}: {
  value: ClothingPreferences;
  onChange(change: ClothingPreferenceChange): void;
}) {
  const [confirming, setConfirming] = useState(false);
  const groups = clothingGroups(value);
  const empty = value.department === null && value.choices.length === 0;
  const remove = (tag: ClothingTag) =>
    onChange({ remove: [{ category: tag.category, value: tag.value }] });
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-1.5">
        <h3 className="text-xs font-semibold tracking-wide text-neutral-600 uppercase dark:text-neutral-400">
          Shop in
        </h3>
        <div className="flex flex-wrap gap-2">
          {DEPARTMENTS.map((department) => {
            const picked = value.department === department;
            return (
              <button
                key={department}
                type="button"
                aria-pressed={picked}
                onClick={() =>
                  onChange(picked ? { clear_department: true } : { set_department: department })
                }
                className={`rounded-full border px-3 py-1 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 dark:focus-visible:outline-neutral-100 ${
                  picked
                    ? "border-neutral-800 bg-neutral-800 text-white dark:border-neutral-100 dark:bg-neutral-100 dark:text-neutral-900"
                    : "border-neutral-400 text-neutral-800 dark:border-neutral-500 dark:text-neutral-200"
                }`}
              >
                {DEPARTMENT_LABELS[department]}
              </button>
            );
          })}
        </div>
      </div>
      <TagGroup label="You like" tags={groups.liked} onRemove={remove} />
      <TagGroup label="You avoid" tags={groups.avoided} onRemove={remove} />
      <TagGroup label="Never shown" tags={groups.excluded} onRemove={remove} />
      {empty && (
        <p className="text-sm text-neutral-600 dark:text-neutral-400">
          Add colours, materials, shapes, looks or brands you want the shopper to remember.
        </p>
      )}
      <AddChoice onAdd={(choice) => onChange({ upsert: [choice] })} />
      {!empty && (
        <div className="flex flex-wrap items-center gap-3">
          {confirming ? (
            <>
              <span className="text-sm">Remove all of these preferences?</span>
              <button
                type="button"
                onClick={() => {
                  onChange({ clear: true, clear_department: true });
                  setConfirming(false);
                }}
                className="rounded-xl bg-red-800 px-4 py-2 text-sm font-medium text-white"
              >
                Yes, clear
              </button>
              <button type="button" onClick={() => setConfirming(false)} className={BUTTON}>
                Cancel
              </button>
            </>
          ) : (
            <button type="button" onClick={() => setConfirming(true)} className={BUTTON}>
              Clear preferences
            </button>
          )}
        </div>
      )}
    </div>
  );
}

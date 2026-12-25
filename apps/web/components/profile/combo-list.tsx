"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { nextIndex } from "@/lib/country-picker";

/**
 * A filter box over a list (combobox and listbox pattern): type to filter, the arrows move the active
 * option, Enter picks it, Escape clears the filter (or, with nothing typed, calls `onEscape`), Home and
 * End jump. The list opens scrolled to the picked option; `autoFocus` puts the cursor in the filter.
 */
export function ComboList<T>({
  label,
  filter,
  keyOf,
  selected,
  onSelect,
  onEscape,
  autoFocus,
  children,
}: {
  label: string;
  filter(query: string): readonly T[];
  keyOf(item: T): string;
  selected: string | null;
  onSelect(item: T): void;
  onEscape?(): void;
  autoFocus?: boolean;
  children(item: T): ReactNode;
}) {
  const id = useId();
  const [query, setQuery] = useState("");
  const [moved, setMoved] = useState<number | null>(null);
  const items = filter(query);
  const picked = items.findIndex((item) => keyOf(item) === selected);
  // The arrows' choice, else the picked option, else the first, so there is always one to act on.
  const active =
    items.length === 0 ? -1 : Math.min(moved ?? (picked >= 0 ? picked : 0), items.length - 1);
  const optionId = (index: number) => `${id}-option-${index}`;

  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => {
    if (autoFocus) input.current?.focus({ preventScroll: true });
    const box = list.current;
    const picked = box?.querySelector<HTMLElement>('[aria-selected="true"]');
    if (box && picked)
      box.scrollTop = Math.max(0, picked.offsetTop - (box.clientHeight - picked.offsetHeight) / 2);
    // once, when the list opens: the filter is not a reason to move it again
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (moved !== null)
      document.getElementById(`${id}-option-${moved}`)?.scrollIntoView({ block: "nearest" });
  }, [id, moved]);

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    const keys: Record<string, () => void> = {
      ArrowDown: () => setMoved(nextIndex(active, 1, items.length)),
      ArrowUp: () => setMoved(nextIndex(active, -1, items.length)),
      Home: () => setMoved(items.length ? 0 : null),
      End: () => setMoved(items.length ? items.length - 1 : null),
      Enter: () => {
        const item = items[active];
        if (item !== undefined) onSelect(item);
      },
      Escape: () => {
        if (query === "" && onEscape) return onEscape();
        setQuery("");
        setMoved(null);
      },
    };
    const act = keys[event.key];
    if (!act) return;
    event.preventDefault();
    act();
  };

  return (
    <div className="flex min-w-0 flex-1 flex-col gap-2">
      <label htmlFor={`${id}-input`} className="text-sm font-medium text-fg">
        {label}
      </label>
      <input
        ref={input}
        id={`${id}-input`}
        type="text"
        role="combobox"
        aria-expanded={true}
        aria-controls={`${id}-list`}
        aria-autocomplete="list"
        aria-activedescendant={active >= 0 ? optionId(active) : undefined}
        autoComplete="off"
        placeholder="Type to filter"
        value={query}
        onChange={(event) => {
          setQuery(event.target.value);
          setMoved(null);
        }}
        onKeyDown={onKeyDown}
        className="min-h-11 rounded-tile border border-line-strong bg-surface px-3 text-sm text-fg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg"
      />
      <ul
        ref={list}
        id={`${id}-list`}
        role="listbox"
        aria-label={label}
        className="relative max-h-64 overflow-y-auto rounded-tile border border-line"
      >
        {items.map((item, index) => {
          const isSelected = keyOf(item) === selected;
          return (
            <li
              key={keyOf(item)}
              id={optionId(index)}
              role="option"
              aria-selected={isSelected}
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => onSelect(item)}
              className={`flex min-h-11 cursor-pointer items-center gap-2 px-3 text-sm ${
                isSelected ? "bg-fg text-bg" : index === active ? "bg-raised" : ""
              }`}
            >
              {children(item)}
            </li>
          );
        })}
        {items.length === 0 && <li className="px-3 py-2 text-sm text-muted">No match</li>}
      </ul>
    </div>
  );
}

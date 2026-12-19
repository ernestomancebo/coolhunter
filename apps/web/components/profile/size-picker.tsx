"use client";

import { LayoutGroup, motion } from "motion/react";
import { transitions } from "@/lib/motion";
import { pickedValue } from "@/lib/size-pickers";

/** One option button; the selected one carries a highlight that slides between options (shared layoutId). */
function Option({ label, selected, onPick }: { label: string; selected: boolean; onPick(): void }) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={onPick}
      className="relative rounded-md px-3 py-1 text-sm focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-neutral-900 dark:focus-visible:outline-neutral-100"
    >
      {selected && (
        <motion.span
          layoutId="highlight"
          transition={transitions.card}
          className="absolute inset-0 rounded-md bg-neutral-800 dark:bg-neutral-100"
        />
      )}
      <span
        className={`relative ${selected ? "text-white dark:text-neutral-900" : "text-neutral-700 dark:text-neutral-300"} ${label === "None" ? "italic" : ""}`}
      >
        {label}
      </span>
    </button>
  );
}

export type PickerGroup = { caption: string | null; values: string[] };

/**
 * One numbering type's column: a title, a None option and the values (in captioned groups when
 * mixed). The LayoutGroup scopes the highlight's layoutId to this column.
 */
export function PickerColumn({
  id,
  title,
  groups,
  selected,
  onPick,
}: {
  id: string;
  title: string;
  groups: PickerGroup[];
  selected: string | undefined;
  onPick(value: string | undefined): void;
}) {
  return (
    <LayoutGroup id={id}>
      <div
        role="group"
        aria-label={title}
        className="flex max-h-60 flex-col gap-0.5 overflow-y-auto pr-1"
      >
        <h3 className="px-3 pb-1 text-xs font-medium uppercase tracking-wide text-neutral-500">
          {title}
        </h3>
        <Option label="None" selected={selected === undefined} onPick={() => onPick(undefined)} />
        {groups.map((group) => (
          <div key={group.caption ?? "all"} className="flex flex-col gap-0.5">
            {group.caption && <p className="px-3 pt-2 text-xs text-neutral-500">{group.caption}</p>}
            {group.values.map((value) => (
              <Option
                key={value}
                label={value}
                selected={selected === value}
                onPick={() => onPick(pickedValue(selected, value))}
              />
            ))}
          </div>
        ))}
      </div>
    </LayoutGroup>
  );
}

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
      className="relative rounded-full px-3 py-1 text-sm focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-fg"
    >
      {selected && (
        <motion.span
          layoutId="highlight"
          transition={transitions.card}
          className="absolute inset-0 rounded-full bg-fg"
        />
      )}
      <span
        className={`relative ${selected ? "text-bg" : "text-fg"} ${label === "None" ? "italic" : ""}`}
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
        className="flex max-h-60 flex-col gap-1 overflow-y-auto pr-1"
      >
        <h3 className="px-3 pb-1 text-xs font-medium uppercase tracking-wide text-muted">
          {title}
        </h3>
        <Option label="None" selected={selected === undefined} onPick={() => onPick(undefined)} />
        {groups.map((group) => (
          <div key={group.caption ?? "all"} className="flex flex-col gap-1">
            {group.caption && <p className="px-3 pt-2 text-xs text-muted">{group.caption}</p>}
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

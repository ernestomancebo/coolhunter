"use client";

import { animate, LayoutGroup, motion } from "motion/react";
import { useEffect, useRef } from "react";
import { transitions } from "@/lib/motion";
import { pickedValue } from "@/lib/size-pickers";

/** One option button; the selected one carries a highlight that slides between options (shared layoutId). */
function Option({ label, selected, onPick }: { label: string; selected: boolean; onPick(): void }) {
  return (
    <button
      type="button"
      data-none={label === "None" ? "" : undefined}
      aria-pressed={selected}
      onClick={onPick}
      className="relative min-h-9 rounded-tile px-3 py-1 text-sm focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-fg"
    >
      {selected && (
        <motion.span
          layoutId="highlight"
          transition={transitions.card}
          className="absolute inset-0 rounded-tile bg-fg"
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
  const column = useRef<HTMLDivElement>(null);
  // Open on the selection: a value near the bottom of a long list would otherwise sit out of sight.
  // Only on mount; picking inside the list must not move it under the pointer.
  // biome-ignore lint/correctness/useExhaustiveDependencies: scroll once, when the column opens
  useEffect(() => {
    const list = column.current;
    const picked = list?.querySelector<HTMLElement>('button[aria-pressed="true"]:not([data-none])');
    if (!list || !picked) return;
    const top = picked.offsetTop - (list.clientHeight - picked.offsetHeight) / 2;
    const to = Math.max(0, Math.min(top, list.scrollHeight - list.clientHeight));
    if (to <= 0) return;
    const controls = animate(0, to, {
      duration: 0.3,
      ease: "easeOut",
      onUpdate: (y) => {
        list.scrollTop = y;
      },
    });
    return () => controls.stop();
  }, []);
  return (
    <LayoutGroup id={id}>
      <div
        ref={column}
        role="group"
        aria-label={title}
        className="relative flex max-h-60 flex-col gap-1 overflow-y-auto pr-1"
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

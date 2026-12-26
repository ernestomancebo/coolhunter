"use client";

import { useId } from "react";
import { Modal } from "@/components/modal";
import { Button } from "@/components/ui/button";
import { type GarmentChange, type GarmentView, type Pattern, PATTERNS } from "@/lib/closet";
import { COLOUR_NAMES, FAMILY_LABELS, GARMENT_TYPES, typeLabel } from "@/lib/closet-types";

type Values = { type: string; color: string; pattern: string };

const valuesOf = (garment: GarmentView): Values => ({
  type: garment.kind.type ?? "",
  color: [...garment.look.colors].sort((a, b) => b.share - a.share)[0]?.name ?? "",
  pattern: garment.look.pattern ?? "",
});

/** What the person changed: a field left as it was, or left empty, is not sent. */
export function changesFrom(garment: GarmentView, values: Values): GarmentChange {
  const before = valuesOf(garment);
  const changed = (key: keyof Values) => values[key] !== "" && values[key] !== before[key];
  return {
    ...(changed("type") && { type: values.type }),
    ...(changed("color") && { color: values.color }),
    ...(changed("pattern") && { pattern: values.pattern as Pattern }),
  };
}

const select = "min-h-11 w-full rounded-tile border border-line-strong bg-surface px-3 text-base";

/** A small dialog to fix a garment's type, colour and pattern. */
export function GarmentEditor({
  garment,
  onSave,
  onClose,
}: {
  garment: GarmentView;
  onSave(change: GarmentChange): void;
  onClose(): void;
}) {
  const titleId = useId();
  const initial = valuesOf(garment);
  return (
    <Modal labelledBy={titleId} onClose={onClose}>
      <form
        className="flex flex-col gap-4 p-6"
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          const change = changesFrom(garment, {
            type: String(data.get("type")),
            color: String(data.get("color")),
            pattern: String(data.get("pattern")),
          });
          if (Object.keys(change).length) onSave(change);
          onClose();
        }}
      >
        <h2 id={titleId} className="text-xl font-semibold">
          What is this?
        </h2>
        <label className="flex flex-col gap-1 text-sm">
          Type
          <select name="type" defaultValue={initial.type} className={select}>
            <option value="">Choose a type</option>
            {Object.entries(GARMENT_TYPES).map(([family, types]) => (
              <optgroup key={family} label={FAMILY_LABELS[family as keyof typeof FAMILY_LABELS]}>
                {types.map((type) => (
                  <option key={type} value={type}>
                    {typeLabel(type)}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          Main colour
          <select name="color" defaultValue={initial.color} className={select}>
            <option value="">Choose a colour</option>
            {COLOUR_NAMES.map((name) => (
              <option key={name} value={name}>
                {typeLabel(name)}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          Pattern
          <select name="pattern" defaultValue={initial.pattern} className={select}>
            <option value="">Choose a pattern</option>
            {PATTERNS.map((pattern) => (
              <option key={pattern} value={pattern}>
                {typeLabel(pattern)}
              </option>
            ))}
          </select>
        </label>
        <div className="flex justify-end gap-3">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary">
            Save
          </Button>
        </div>
      </form>
    </Modal>
  );
}

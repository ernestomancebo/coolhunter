"use client";

import { Tile } from "@/components/ui/tile";
import type { Item } from "@/lib/add-clothes-controller";
import type { GarmentView } from "@/lib/closet";
import { garmentName } from "@/lib/closet-groups";
import { GarmentPicture, PhotoPreview } from "./garment-picture";

/** The photos as toggle tiles; a photo no longer on the device shows its cutout or a numbered card. */
export function GarmentGrid({
  label,
  items,
  garments,
  selected,
  disabled,
  onToggle,
  asFound = false,
}: {
  label: string;
  items: Item[];
  garments: GarmentView[];
  selected: ReadonlySet<string>;
  disabled: boolean;
  onToggle(id: string): void;
  /** Saved garments with no photo here show as what was found, not as numbered cards. */
  asFound?: boolean;
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className="grid w-full grid-cols-3 gap-3 sm:grid-cols-4 lg:grid-cols-5"
    >
      {items.map((item, index) => {
        const { id } = item;
        if (!id) return null;
        const picked = selected.has(id);
        const garment = garments.find((g) => g.id === id);
        // asked again, a garment with no photo here is shown and named as what was found
        const found = !item.preview && garment && (asFound || garment.has_picture);
        return (
          <Tile
            key={id}
            selected={picked}
            disabled={disabled}
            onClick={() => onToggle(id)}
            className="relative aspect-square w-full"
            label={
              <span className="sr-only">
                {found && asFound
                  ? `Photo ${index + 1}: ${garmentName(garment)}`
                  : `Photo ${index + 1}`}
              </span>
            }
            icon={
              <span className="absolute inset-2">
                {found ? (
                  <GarmentPicture garment={garment} />
                ) : (
                  <PhotoPreview src={item.preview} number={index + 1} />
                )}
                {picked && (
                  <span
                    aria-hidden="true"
                    className="absolute right-1 top-1 flex size-7 items-center justify-center rounded-full bg-fg text-sm text-bg"
                  >
                    ✓
                  </span>
                )}
              </span>
            }
          />
        );
      })}
    </div>
  );
}

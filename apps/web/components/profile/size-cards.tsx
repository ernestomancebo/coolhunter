"use client";

import { AnimatePresence, motion } from "motion/react";
import { Fragment, useCallback, useEffect, useRef, useState, type ComponentType } from "react";
import type { Gender } from "@/lib/profile";
import { transitions, variants } from "@/lib/motion";
import { canWiden, numberGroups, outsideOwnTable, pickerGender, setSlot } from "@/lib/size-pickers";
import { footwearOptions, sizeOptions } from "@/lib/size-systems";
import { summary, UI_CLASSES, type FootwearScale, type UiClass, type UiSizes } from "@/lib/sizes";
import { Tile } from "@/components/ui/tile";
import { OuterIcon, Pants, Sneaker, TShirt } from "./icons";
import { PickerColumn, type PickerGroup } from "./size-picker";

const CLASSES: Record<UiClass, { label: string; Icon: ComponentType<{ className?: string }> }> = {
  outer: { label: "Outerwear", Icon: OuterIcon },
  top: { label: "Top", Icon: TShirt },
  bottom: { label: "Bottom", Icon: Pants },
  feet: { label: "Feet", Icon: Sneaker },
};
const SCALES: FootwearScale[] = ["EU", "US", "UK"];

const plain = (values: string[]): PickerGroup[] => [{ caption: null, values }];

/** The open class's columns, one per numbering type. */
function Columns({
  cls,
  gender,
  value,
  onChange,
  reveal,
}: {
  cls: UiClass;
  gender: Gender | null;
  value: UiSizes;
  onChange(next: UiSizes): void;
  /** Brings the picker into view after it grew (the Feet Size column appears past the right edge). */
  reveal(): void;
}) {
  const size = value[cls] ?? {};
  // Footwear is stored as "EU 43": a scale alone is not saved, and the profile reloads without it.
  // Keep the picked scale here until a size completes it, so the Size column stays up.
  const [pendingScale, setPendingScale] = useState<FootwearScale | undefined>();
  const scale = size.scale ?? pendingScale;
  useEffect(() => {
    if (cls === "feet" && scale) reveal();
  }, [cls, scale, reveal]);
  const [chosen, setChosen] = useState<Partial<Record<UiClass, boolean>>>({});
  // A stored value only in the other table opens the class widened, so it shows highlighted.
  const widened = chosen[cls] ?? outsideOwnTable(gender, cls, value[cls]);
  const shown = pickerGender(gender, widened);
  const set = (patch: Parameters<typeof setSlot>[2]) => onChange(setSlot(value, cls, patch));
  const toggle = canWiden(gender) && (
    <button
      type="button"
      aria-expanded={widened}
      onClick={() => setChosen({ ...chosen, [cls]: !widened })}
      className="self-start min-h-9 rounded-tile px-3 text-xs text-muted underline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-fg"
    >
      {widened ? "Show fewer sizes" : "Show all sizes"}
    </button>
  );
  if (cls === "feet") {
    return (
      <>
        {toggle}
        <PickerColumn
          id="feet-scale"
          title="Scale"
          groups={plain(SCALES)}
          selected={scale}
          onPick={(next) => {
            setPendingScale(next as FootwearScale | undefined);
            set({ scale: next as FootwearScale | undefined });
          }}
        />
        {scale && (
          <PickerColumn
            id="feet-size"
            title="Size"
            groups={plain(footwearOptions(shown, scale))}
            selected={size.size}
            onPick={(next) => set({ scale, size: next })}
          />
        )}
      </>
    );
  }
  const options = sizeOptions(shown, cls);
  const groups = numberGroups(shown, cls, options.numbers).map((g) => ({
    caption: g.label,
    values: g.values,
  }));
  return (
    <>
      {toggle}
      <PickerColumn
        id={`${cls}-letters`}
        title="Letters"
        groups={plain(options.letters)}
        selected={size.letter}
        onPick={(letter) => set({ letter })}
      />
      <PickerColumn
        id={`${cls}-numbers`}
        title="Numbers"
        groups={groups}
        selected={size.number}
        onPick={(number) => set({ number })}
      />
      {options.waists.length > 0 && (
        <PickerColumn
          id={`${cls}-waist`}
          title="Waist"
          groups={plain(options.waists)}
          selected={size.waist}
          onPick={(waist) => set({ waist })}
        />
      )}
      {options.lengths.length > 0 && (
        <PickerColumn
          id={`${cls}-length`}
          title="Length"
          groups={plain(options.lengths)}
          selected={size.length}
          onPick={(length) => set({ length })}
        />
      )}
    </>
  );
}

/**
 * One row of class cards with the picked values under each. Clicking a card opens its pickers to the
 * right of the row, closing the one before. `initialOpen` is the class open on first render: none by
 * default; a class name opens that one.
 */
export function SizeCards({
  gender,
  value,
  onChange,
  initialOpen = null,
}: {
  gender: Gender | null;
  value: UiSizes;
  onChange(next: UiSizes): void;
  initialOpen?: UiClass | null;
}) {
  const [open, setOpen] = useState<UiClass | null>(initialOpen);
  const pickerRef = useRef<HTMLDivElement>(null);
  const reveal = useCallback(
    () =>
      pickerRef.current?.scrollIntoView({
        inline: "nearest",
        block: "nearest",
        behavior: "smooth",
      }),
    [],
  );
  return (
    // The cards and the open picker share one row. It never wraps; when the picker is wider than the
    // room left, the row scrolls sideways (and the picker is brought into view as it opens).
    <div
      data-size-scroll
      className="mx-auto max-w-full overflow-x-auto px-2 pt-2 pb-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
    >
      <div data-size-row className="flex w-max flex-nowrap items-start gap-3">
        {UI_CLASSES.map((cls) => {
          const { label, Icon } = CLASSES[cls];
          const active = open === cls;
          const text = summary(cls, value) || "None";
          return (
            // The class's card, then its picker straight after it, so the picker opens to the right of
            // the card that was clicked and pushes the later cards along.
            <Fragment key={cls}>
              <Tile
                label={label}
                icon={<Icon className="size-8" />}
                selected={active}
                elevated
                aria-expanded={active}
                aria-describedby={`size-summary-${cls}`}
                onClick={() => setOpen(active ? null : cls)}
                className="size-20 text-xs"
                wrapperClassName="w-24 shrink-0"
                caption={
                  <div id={`size-summary-${cls}`}>
                    <AnimatePresence mode="wait" initial={false}>
                      <motion.span
                        key={text}
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        exit={{ opacity: 0 }}
                        transition={transitions.card}
                        className={`text-center text-xs ${text === "None" ? "text-muted italic" : "text-fg"}`}
                      >
                        {text}
                      </motion.span>
                    </AnimatePresence>
                  </div>
                }
              />
              <AnimatePresence initial={false}>
                {active && (
                  <motion.div
                    key={cls}
                    data-picker={cls}
                    role="group"
                    aria-label={`${label} sizes`}
                    variants={variants.picker}
                    initial="closed"
                    animate="open"
                    exit="closed"
                    transition={transitions.picker}
                    onAnimationComplete={(definition) => {
                      if (definition === "open") reveal();
                    }}
                    ref={(el) => {
                      // Keep the newest picker; one animating out must not clear it on unmount.
                      if (el) pickerRef.current = el;
                    }}
                    className="flex h-64 shrink-0 gap-3 overflow-hidden whitespace-nowrap rounded-tile bg-surface border border-line p-2"
                  >
                    <Columns
                      cls={cls}
                      gender={gender}
                      value={value}
                      onChange={onChange}
                      reveal={reveal}
                    />
                  </motion.div>
                )}
              </AnimatePresence>
            </Fragment>
          );
        })}
      </div>
    </div>
  );
}

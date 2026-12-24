"use client";

import { AnimatePresence, motion } from "motion/react";
import { Fragment, useRef, useState, type ComponentType } from "react";
import type { Gender } from "@/lib/profile";
import { transitions, variants } from "@/lib/motion";
import { canWiden, numberGroups, outsideOwnTable, pickerGender, setSlot } from "@/lib/size-pickers";
import { footwearOptions, sizeOptions } from "@/lib/size-systems";
import { summary, UI_CLASSES, type FootwearScale, type UiClass, type UiSizes } from "@/lib/sizes";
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
}: {
  cls: UiClass;
  gender: Gender | null;
  value: UiSizes;
  onChange(next: UiSizes): void;
}) {
  const size = value[cls] ?? {};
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
      className="self-start rounded-md px-3 py-1 text-xs text-neutral-600 underline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-neutral-900 dark:text-neutral-400 dark:focus-visible:outline-neutral-100"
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
          selected={size.scale}
          onPick={(scale) => set({ scale: scale as FootwearScale | undefined })}
        />
        {size.scale && (
          <PickerColumn
            id="feet-size"
            title="Size"
            groups={plain(footwearOptions(shown, size.scale))}
            selected={size.size}
            onPick={(next) => set({ size: next })}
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
 * right of the row, closing the one before. `initialOpen` is the class open on first render: Top by
 * default so the first screen is not empty; `null` opens none.
 */
export function SizeCards({
  gender,
  value,
  onChange,
  initialOpen = "top",
}: {
  gender: Gender | null;
  value: UiSizes;
  onChange(next: UiSizes): void;
  initialOpen?: UiClass | null;
}) {
  const [open, setOpen] = useState<UiClass | null>(initialOpen);
  const pickerRef = useRef<HTMLDivElement>(null);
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
              <div className="flex w-24 shrink-0 flex-col items-center gap-2">
                <motion.button
                  type="button"
                  aria-expanded={active}
                  aria-describedby={`size-summary-${cls}`}
                  onClick={() => setOpen(active ? null : cls)}
                  animate={{ y: active ? -4 : 0, scale: active ? 1.04 : 1 }}
                  whileTap={{ scale: 0.97 }}
                  transition={transitions.card}
                  className={`flex size-20 flex-col items-center justify-center gap-1 rounded-2xl text-xs shadow-md focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 dark:focus-visible:outline-neutral-100 ${
                    active
                      ? "bg-neutral-800 text-white dark:bg-neutral-100 dark:text-neutral-900"
                      : "bg-neutral-200 text-neutral-700 dark:bg-neutral-800 dark:text-neutral-300"
                  }`}
                >
                  <Icon className="size-8" />
                  <span>{label}</span>
                </motion.button>
                <div id={`size-summary-${cls}`}>
                  <AnimatePresence mode="wait" initial={false}>
                    <motion.span
                      key={text}
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      exit={{ opacity: 0 }}
                      transition={transitions.card}
                      className={`text-center text-xs ${text === "None" ? "text-neutral-400 italic" : "text-neutral-700 dark:text-neutral-200"}`}
                    >
                      {text}
                    </motion.span>
                  </AnimatePresence>
                </div>
              </div>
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
                      if (definition === "open")
                        pickerRef.current?.scrollIntoView({
                          inline: "nearest",
                          block: "nearest",
                          behavior: "smooth",
                        });
                    }}
                    ref={(el) => {
                      // Keep the newest picker; one animating out must not clear it on unmount.
                      if (el) pickerRef.current = el;
                    }}
                    className="flex h-64 shrink-0 gap-3 overflow-hidden whitespace-nowrap rounded-xl bg-neutral-100 p-2 dark:bg-neutral-900"
                  >
                    <Columns cls={cls} gender={gender} value={value} onChange={onChange} />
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

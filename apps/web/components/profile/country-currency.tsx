"use client";

import { AnimatePresence, motion } from "motion/react";
import { useRef, useState, type ReactNode, type RefObject } from "react";
import { COUNTRIES, CURRENCIES, flagUrl } from "@/lib/countries";
import { filterCountries, filterCurrencies, pickCountry } from "@/lib/country-picker";
import { transitions } from "@/lib/motion";
import { revealInView } from "@/lib/smooth-scroll";
import { ComboList } from "./combo-list";
import { CaretDown } from "./icons";

type Location = { country: string | null; currency: string | null };
type Open = "country" | "currency" | null;

function Flag({ code }: { code: string }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element -- a flag SVG shares a mask id, so it cannot be inlined or resized by next/image
    <img
      src={flagUrl(code)}
      alt=""
      width={20}
      height={20}
      loading="lazy"
      className="size-5 shrink-0 rounded-full"
    />
  );
}

/** The searchable list, opening below its trigger by height, then easing the page so all of it shows. */
function Panel({ show, children }: { show: boolean; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  return (
    <AnimatePresence initial={false}>
      {show && (
        <motion.div
          key="panel"
          ref={box}
          variants={{ closed: { height: 0, opacity: 0 }, open: { height: "auto", opacity: 1 } }}
          initial="closed"
          animate="open"
          exit="closed"
          transition={transitions.row}
          onAnimationComplete={(definition) => {
            if (definition === "open" && box.current) revealInView(box.current);
          }}
          className="-m-1 overflow-hidden"
        >
          <div className="p-1">{children}</div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

/**
 * Country as a closed field that opens a searchable list, and the currency as a line under it with a
 * Change link that opens its own list. Picking a country selects its usual currency, still editable.
 * One list is open at a time; picking or Escape closes it and returns focus to what opened it.
 * `initialOpen` is the list open on first render (none by default).
 */
export function CountryCurrency({
  country,
  currency,
  onChange,
  initialOpen = null,
}: Location & { onChange(next: Location): void; initialOpen?: Open }) {
  const [open, setOpen] = useState<Open>(initialOpen);
  const countryButton = useRef<HTMLButtonElement>(null);
  const currencyButton = useRef<HTMLButtonElement>(null);
  const close = (returnTo: RefObject<HTMLButtonElement | null>) => {
    setOpen(null);
    returnTo.current?.focus({ preventScroll: true });
  };
  const place = COUNTRIES.find((c) => c.code === country);
  const money = CURRENCIES.find((c) => c.code === currency);
  return (
    <div className="flex w-full max-w-md flex-col gap-3">
      <div className="flex flex-col gap-2">
        <span id="country-field-label" className="text-sm font-medium text-fg">
          Country
        </span>
        <button
          ref={countryButton}
          type="button"
          aria-haspopup="listbox"
          aria-expanded={open === "country"}
          aria-labelledby="country-field-label country-field-value"
          onClick={() => setOpen(open === "country" ? null : "country")}
          className="flex min-h-11 items-center gap-2 rounded-tile border border-line-strong bg-surface px-3 text-left text-sm text-fg hover:bg-raised focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg"
        >
          {place && <Flag code={place.code} />}
          <span
            id="country-field-value"
            className={`min-w-0 flex-1 truncate ${place ? "" : "text-muted"}`}
          >
            {place ? place.name : "Choose a country"}
          </span>
          <CaretDown
            aria-hidden="true"
            className={`size-4 shrink-0 text-muted transition-transform ${open === "country" ? "rotate-180" : ""}`}
          />
        </button>
        <Panel show={open === "country"}>
          <ComboList
            label="Search countries"
            filter={filterCountries}
            keyOf={(c) => c.code}
            selected={country}
            autoFocus
            onEscape={() => close(countryButton)}
            onSelect={(c) => {
              onChange(pickCountry(c.code, currency));
              close(countryButton);
            }}
          >
            {(c) => (
              <>
                <Flag code={c.code} />
                <span>{c.name}</span>
              </>
            )}
          </ComboList>
        </Panel>
      </div>
      <div className="flex flex-col gap-2">
        <p className="flex items-center gap-2 text-sm text-fg">
          <span className="text-muted">Currency</span>
          <span className="font-medium">
            {money
              ? `${money.code}${money.symbol !== money.code ? ` ${money.symbol}` : ""}`
              : "Not set"}
          </span>
          <button
            ref={currencyButton}
            type="button"
            aria-haspopup="listbox"
            aria-expanded={open === "currency"}
            onClick={() => setOpen(open === "currency" ? null : "currency")}
            className="min-h-9 rounded-tile px-2 text-muted underline hover:text-fg focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-fg"
          >
            {open === "currency" ? "Close" : money ? "Change" : "Choose"}
          </button>
        </p>
        <Panel show={open === "currency"}>
          <ComboList
            label="Search currencies"
            filter={filterCurrencies}
            keyOf={(c) => c.code}
            selected={currency}
            autoFocus
            onEscape={() => close(currencyButton)}
            onSelect={(c) => {
              onChange({ country, currency: c.code });
              close(currencyButton);
            }}
          >
            {(c) => (
              <>
                <span className="w-10 shrink-0 font-medium">{c.code}</span>
                {c.symbol !== c.code && (
                  <span className="w-8 shrink-0 text-center">{c.symbol}</span>
                )}
                <span className="min-w-0 truncate">{c.name}</span>
              </>
            )}
          </ComboList>
        </Panel>
      </div>
    </div>
  );
}

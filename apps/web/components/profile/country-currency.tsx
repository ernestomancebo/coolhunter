"use client";

import { flagUrl } from "@/lib/countries";
import { filterCountries, filterCurrencies, pickCountry } from "@/lib/country-picker";
import { ComboList } from "./combo-list";

type Location = { country: string | null; currency: string | null };

/** Two searchable lists, country with flags and currency with code and symbol. Picking a country selects its usual currency, still editable. */
export function CountryCurrency({
  country,
  currency,
  onChange,
}: Location & { onChange(next: Location): void }) {
  return (
    <div className="flex w-full flex-col gap-6 sm:flex-row">
      <ComboList
        label="Country"
        filter={filterCountries}
        keyOf={(c) => c.code}
        selected={country}
        onSelect={(c) => onChange(pickCountry(c.code, currency))}
      >
        {(c) => (
          <>
            {/* eslint-disable-next-line @next/next/no-img-element -- a flag SVG shares a mask id, so it cannot be inlined or resized by next/image */}
            <img
              src={flagUrl(c.code)}
              alt=""
              width={20}
              height={20}
              loading="lazy"
              className="size-5 shrink-0 rounded-full"
            />
            <span>{c.name}</span>
          </>
        )}
      </ComboList>
      <ComboList
        label="Currency"
        filter={filterCurrencies}
        keyOf={(c) => c.code}
        selected={currency}
        onSelect={(c) => onChange({ country, currency: c.code })}
      >
        {(c) => (
          <>
            <span className="w-10 shrink-0 font-medium">{c.code}</span>
            {c.symbol !== c.code && <span className="w-8 shrink-0 text-center">{c.symbol}</span>}
            <span className="min-w-0 truncate">{c.name}</span>
          </>
        )}
      </ComboList>
    </div>
  );
}

"use client";

import { useEffect, useState } from "react";
import {
  type FragranceDetail,
  type FragranceItem,
  type FragrancesPartData,
  fetchFragranceDetails,
  noteLine,
} from "@/lib/fragrances";
import { FragranceCredit } from "./fragrance-quiz/favorite-search";
import { PerfumeIcon, ScentIcon } from "./fragrance-quiz/fragrance-icons";
import { buttonClass } from "./ui/button";
import { ResultCard } from "./ui/result-card";

export type FragranceDetails = FragranceDetail[] | null | "loading";

/** Fetches notes and links once while the panel shows this reference; aborts on close or change. */
export function useFragranceDetails(part: FragrancesPartData): FragranceDetails {
  const [state, setState] = useState<{ key: string; details: FragranceDetail[] | null } | null>(
    null,
  );
  const ids = part.items.map((item) => item.id).join(",");
  const key = `${part.searchId}:${ids}`;
  useEffect(() => {
    const controller = new AbortController();
    void fetchFragranceDetails(ids.split(","), controller.signal).then((details) => {
      if (!controller.signal.aborted) setState({ key, details });
    });
    return () => controller.abort();
  }, [key, ids]);
  return state?.key === key ? state.details : "loading";
}

const GLYPH_BY_ACCORD: Record<string, string> = {
  citrus: "citrus",
  green: "green",
  aromatic: "green",
  herbal: "green",
  aquatic: "water",
  marine: "water",
  water: "water",
  floral: "floral",
  woody: "woods",
  woods: "woods",
  mossy: "moss",
  spicy: "spice",
  warm: "spice",
  smoky: "smoke",
  leather: "smoke",
  musky: "musk",
  musk: "musk",
  fresh: "fresh",
};

/** The scent family drawn as a glyph, from the first accord we know; a bottle otherwise. */
function Glyph({ accords }: { accords: string[] }) {
  const id = accords.map((a) => GLYPH_BY_ACCORD[a.toLowerCase()]).find(Boolean);
  const size = "size-12 text-muted";
  return (
    <div className="flex h-full items-center justify-center">
      {id ? (
        <ScentIcon id={id} className={size} />
      ) : (
        <PerfumeIcon aria-hidden="true" className={size} />
      )}
    </div>
  );
}

function Card({
  item,
  details,
  index,
}: {
  item: FragranceItem;
  details: FragranceDetails;
  index: number;
}) {
  const detail = Array.isArray(details) ? details.find((d) => d.id === item.id) : undefined;
  const meta = [item.house, item.concentration].filter(Boolean).join(" · ");
  return (
    <ResultCard
      index={index}
      ratio="wide"
      media={<Glyph accords={detail?.accords ?? []} />}
      eyebrow={meta}
      title={item.name}
      reasons={item.reasons}
      action={
        detail?.url ? (
          <a
            href={detail.url}
            target="_blank"
            rel="noopener noreferrer"
            className={`${buttonClass("secondary", "sm")} w-full`}
          >
            Explore on 10ML
          </a>
        ) : undefined
      }
    >
      {item.status === "assumed_concentration" && (
        <p className="text-xs text-muted">Concentration assumed</p>
      )}
      {details === "loading" && (
        <div
          aria-hidden="true"
          className="h-4 w-3/4 animate-pulse rounded bg-raised motion-reduce:animate-none"
        />
      )}
      {detail && detail.notes.length > 0 && (
        <p className="line-clamp-2 text-sm">{noteLine(detail.notes)}</p>
      )}
      {detail?.projectionLabel && <p className="text-xs text-muted">{detail.projectionLabel}</p>}
      {item.reasons.length === 0 && <p className="text-xs text-muted">Also in the index</p>}
    </ResultCard>
  );
}

const note = "rounded-tile bg-raised px-3 py-2 text-sm text-muted";

/** The cards of one fragrance search; the shell, header and criteria chips belong to the panel. */
export function FragranceResultsView({
  part,
  details,
}: {
  part: FragrancesPartData;
  details: FragranceDetails;
}) {
  return (
    <div className="flex flex-col gap-3">
      {part.nothingMatched && (
        <p className={note}>None of the picks match what you said, here is what is closest.</p>
      )}
      {part.generic && <p className={note}>Not tailored yet, tell me what you like</p>}
      {part.relaxed && <p className={note}>I widened the search to find these.</p>}
      <ul aria-label="Fragrances" className="grid grid-cols-2 gap-4 xl:grid-cols-3">
        {part.items.map((item, index) => (
          <Card key={item.id} item={item} details={details} index={index} />
        ))}
      </ul>
      <FragranceCredit />
    </div>
  );
}

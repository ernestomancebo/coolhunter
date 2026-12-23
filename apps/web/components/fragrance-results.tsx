"use client";

import { motion } from "motion/react";
import { useEffect, useState } from "react";
import {
  type FragranceDetail,
  type FragranceItem,
  type FragrancesPartData,
  fetchFragranceDetails,
  noteLine,
} from "@/lib/fragrances";
import { staggerDelay, transitions, variants } from "@/lib/motion";
import { FragranceCredit } from "./fragrance-quiz/favorite-search";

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
    <motion.li
      variants={variants.reveal}
      initial="hidden"
      animate="show"
      transition={{ ...transitions.row, delay: staggerDelay(index) }}
      className="flex flex-col gap-1 rounded-xl border border-neutral-200 p-3 text-sm dark:border-neutral-700"
    >
      <p className="text-xs text-neutral-600 dark:text-neutral-400">{meta}</p>
      <h3 className="font-semibold">{item.name}</h3>
      {item.status === "assumed_concentration" && (
        <p className="text-xs text-neutral-600 dark:text-neutral-400">Concentration assumed</p>
      )}
      {details === "loading" && (
        <div aria-hidden="true" className="space-y-1">
          <div className="h-4 w-3/4 animate-pulse rounded bg-neutral-100 motion-reduce:animate-none dark:bg-neutral-800" />
        </div>
      )}
      {detail && detail.notes.length > 0 && <p>{noteLine(detail.notes)}</p>}
      {detail?.projectionLabel && (
        <p className="text-neutral-600 dark:text-neutral-400">{detail.projectionLabel}</p>
      )}
      {item.reasons.length > 0 ? (
        <ul aria-label="Why it fits" className="mt-1 flex flex-wrap gap-1">
          {item.reasons.map((reason) => (
            <li
              key={reason}
              className="rounded-full bg-emerald-50 px-2 py-0.5 text-xs text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200"
            >
              {reason}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-xs text-neutral-600 dark:text-neutral-400">Also in the index</p>
      )}
      {detail?.url && (
        <a
          href={detail.url}
          target="_blank"
          rel="noopener noreferrer"
          className="mt-auto pt-1 underline"
        >
          Explore on 10ML
        </a>
      )}
    </motion.li>
  );
}

const note =
  "rounded-lg bg-neutral-100 px-3 py-2 text-sm text-neutral-700 dark:bg-neutral-800 dark:text-neutral-300";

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
      <ul aria-label="Fragrances" className="grid grid-cols-2 gap-3 xl:grid-cols-3">
        {part.items.map((item, index) => (
          <Card key={item.id} item={item} details={details} index={index} />
        ))}
      </ul>
      <FragranceCredit />
    </div>
  );
}

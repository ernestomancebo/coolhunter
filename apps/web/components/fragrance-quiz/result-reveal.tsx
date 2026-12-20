import type {
  FragranceDefinition,
  FragrancePreview,
  FragranceQuestionId,
  Family,
} from "@/lib/fragrance-quiz";
import { DATA_CREDIT_URL } from "@/lib/fragrance-quiz";
import { FragranceCredit } from "./favorite-search";
import { PerfumeIcon } from "./fragrance-icons";

const colours: Record<Family, string> = {
  fresh: "#7daba6",
  floral: "#c994a2",
  amber: "#c08a57",
  woody: "#8c795b",
};
const label = (definition: FragranceDefinition, key: FragranceQuestionId, id: string) =>
  definition.questions.find((q) => q.id === key)?.options.find((o) => o.id === id)?.label ?? id;
function sampleLink(raw: string | null): string | null {
  if (!raw || raw.replace(/\/$/, "") === DATA_CREDIT_URL) return null;
  try {
    const url = new URL(raw);
    return url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
}
export function FragranceResult({
  result,
  definition,
  busy,
  onReview,
  onConfirm,
}: {
  result: FragrancePreview;
  definition: FragranceDefinition;
  busy: boolean;
  onReview: () => void;
  onConfirm: () => void;
}) {
  const { preferences, matches, availability } = result;
  const answers = preferences.answers;
  const fragranceFree = answers.avoids.includes("no-fragrance");
  const hasFamily = preferences.affinities.some((a) => a.percent > 0);
  return (
    <div className="w-full space-y-5">
      <section className="rounded-2xl border border-neutral-300 bg-neutral-50 p-5 text-center dark:border-neutral-700 dark:bg-neutral-900">
        <h2 className="text-xl font-semibold">{preferences.title}</h2>
        <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-400">
          {fragranceFree
            ? "No fragrance suggestions. You can save this preference in My Profile."
            : hasFamily
              ? "Your strongest fragrance affinities"
              : "Explore different scents to discover your preferences."}
        </p>
      </section>
      {!fragranceFree && hasFamily && (
        <ul className="space-y-2" aria-label="Fragrance family affinities">
          {preferences.affinities.map((a) => (
            <li key={a.family} className="flex items-center gap-3">
              <span className="w-16 capitalize">{a.family}</span>
              <span className="h-2 flex-1 overflow-hidden rounded-full bg-neutral-200 dark:bg-neutral-800">
                <span
                  className="block h-full rounded-full"
                  style={{ width: `${a.percent}%`, backgroundColor: colours[a.family] }}
                />
              </span>
              <strong className="w-10 text-right text-sm">{Math.round(a.percent)}%</strong>
            </li>
          ))}
        </ul>
      )}
      <section className="space-y-3 rounded-2xl border border-neutral-300 p-4 dark:border-neutral-700">
        {answers.favourites.length > 0 && (
          <div className="space-y-2">
            <p className="text-sm font-semibold">Fragrances you enjoy</p>
            <ul className="space-y-1 text-sm">
              {answers.favourites.map((f) => (
                <li key={f.provider_id ?? f.label}>
                  {f.label}
                  {!f.provider_id && " (unverified name)"}
                </li>
              ))}
            </ul>
            {answers.favourites.some((f) => f.provider_id) && <FragranceCredit />}
          </div>
        )}
        {(["notes", "moods", "impressions", "occasions", "projection", "avoids"] as const).map(
          (key) => {
            const raw = answers[key];
            const ids = (typeof raw === "string" ? [raw] : raw).filter(
              (id) => id && id !== "unsure" && id !== "no-fragrance",
            );
            if (!ids.length) return null;
            return (
              <div className="flex flex-wrap items-center gap-2" key={key}>
                <span className="text-sm font-semibold capitalize">
                  {key === "avoids" ? "Avoid" : key}
                </span>
                {ids.map((id) => (
                  <span
                    key={id}
                    className="rounded-full bg-neutral-100 px-3 py-1 text-sm dark:bg-neutral-800"
                  >
                    {label(definition, key, id)}
                  </span>
                ))}
              </div>
            );
          },
        )}
      </section>
      {!fragranceFree && (
        <section className="space-y-3">
          <h2 className="text-lg font-semibold">Fragrances to sample</h2>
          {availability === "unavailable" && (
            <p role="status" className="text-sm">
              Fragrance suggestions are temporarily unavailable. You can still save your
              preferences.
            </p>
          )}
          {availability === "partial" && (
            <p role="status" className="text-sm">
              Some fragrance suggestions are temporarily unavailable.
            </p>
          )}
          {availability === "ready" && !matches.length && (
            <p className="text-sm text-neutral-600 dark:text-neutral-400">
              No matching fragrances yet. Discover scents as you build your preferences.
            </p>
          )}
          {matches.slice(0, 3).map(({ fragrance: f, reasons }) => {
            const notes = f.key_notes?.length
              ? f.key_notes
              : [
                  ...(f.pyramid?.top ?? []),
                  ...(f.pyramid?.heart ?? []),
                  ...(f.pyramid?.base ?? []),
                ];
            const url = sampleLink(f.source_url);
            return (
              <article
                key={f.id}
                className="flex gap-4 rounded-2xl border border-neutral-300 p-4 dark:border-neutral-700"
              >
                <span className="grid size-16 shrink-0 place-items-center rounded-xl bg-neutral-100 dark:bg-neutral-800">
                  <PerfumeIcon className="size-12" />
                </span>
                <div className="space-y-1">
                  <p className="text-xs text-neutral-600 dark:text-neutral-400">
                    {[f.house, f.concentration].filter(Boolean).join(" · ")}
                  </p>
                  <h3 className="font-semibold">{f.name}</h3>
                  {notes.length > 0 && <p className="text-sm">{[...new Set(notes)].join(" · ")}</p>}
                  {reasons.length > 0 && (
                    <p className="text-sm text-neutral-600 dark:text-neutral-400">
                      {reasons.join(" · ")}
                    </p>
                  )}
                  {url && (
                    <a
                      href={url}
                      target="_blank"
                      rel="noreferrer"
                      className="text-sm font-medium underline"
                    >
                      Explore fragrance ↗
                    </a>
                  )}
                </div>
              </article>
            );
          })}
          {matches.length > 0 && <FragranceCredit />}
          <p className="text-xs text-neutral-600 dark:text-neutral-400">
            Try a sample on your skin to discover how the fragrance develops and whether it suits
            you.
          </p>
        </section>
      )}
      <div className="flex justify-between gap-3">
        <button
          type="button"
          disabled={busy}
          onClick={onReview}
          className="rounded-xl border border-neutral-400 px-4 py-3 text-sm disabled:opacity-40"
        >
          Review answers
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onConfirm}
          className="rounded-xl bg-neutral-900 px-4 py-3 text-sm font-medium text-white disabled:opacity-40 dark:bg-neutral-100 dark:text-neutral-900"
        >
          {busy ? "Saving…" : "Confirm and save"}
        </button>
      </div>
    </div>
  );
}

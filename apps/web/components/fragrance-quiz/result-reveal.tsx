import { buttonClass } from "@/components/ui/button";
import type {
  Family,
  FragranceDefinition,
  FragrancePreview,
  FragranceQuestionId,
} from "@/lib/fragrance-quiz";
import { DATA_CREDIT_URL } from "@/lib/fragrance-quiz";
import { mergedNotes, noteLine } from "@/lib/fragrances";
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
      <section className="rounded-card border border-line bg-raised p-5 text-center">
        <h2 className="text-xl font-semibold">{preferences.title}</h2>
        <p className="mt-1 text-sm text-muted">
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
              <span className="h-2 flex-1 overflow-hidden rounded-full bg-raised">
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
      <section className="space-y-3 rounded-card border border-line p-4">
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
                  <span key={id} className="rounded-full bg-raised px-3 py-1 text-sm">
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
            <p className="text-sm text-muted">
              No matching fragrances yet. Discover scents as you build your preferences.
            </p>
          )}
          {matches.slice(0, 3).map(({ fragrance: f, reasons }) => {
            const notes = mergedNotes(f.key_notes, f.pyramid);
            const url = sampleLink(f.source_url);
            return (
              <article key={f.id} className="flex gap-4 rounded-card border border-line p-4">
                <span className="grid size-16 shrink-0 place-items-center rounded-tile bg-raised">
                  <PerfumeIcon className="size-12" />
                </span>
                <div className="space-y-1">
                  <p className="text-xs text-muted">
                    {[f.house, f.concentration].filter(Boolean).join(" · ")}
                  </p>
                  <h3 className="font-semibold">{f.name}</h3>
                  {notes.length > 0 && <p className="text-sm">{noteLine(notes)}</p>}
                  {reasons.length > 0 && (
                    <p className="text-sm text-muted">{reasons.join(" · ")}</p>
                  )}
                  {url && (
                    <a
                      href={url}
                      target="_blank"
                      rel="noreferrer"
                      className={`${buttonClass("secondary", "sm")} mt-1 w-fit`}
                    >
                      Explore fragrance ↗
                    </a>
                  )}
                </div>
              </article>
            );
          })}
          {matches.length > 0 && <FragranceCredit />}
          <p className="text-xs text-muted">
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
          className={buttonClass("secondary")}
        >
          Review answers
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onConfirm}
          className={buttonClass("primary")}
        >
          {busy ? "Saving…" : "Confirm and save"}
        </button>
      </div>
    </div>
  );
}

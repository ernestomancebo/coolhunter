import { compareNotes } from "@/lib/fragrance-compare";
import type { FragranceDetail, FragranceItem, FragrancesPartData } from "@/lib/fragrances";
import { FragranceCredit } from "./fragrance-quiz/favorite-search";
import type { FragranceDetails } from "./fragrance-results";

const muted = "text-neutral-600 dark:text-neutral-400";
const border = "border-neutral-200 dark:border-neutral-700";

const list = (terms: string[]): string => (terms.length > 0 ? terms.join(" · ") : "None");

function Name({ item }: { item: FragranceItem }) {
  const meta = [item.house, item.concentration].filter(Boolean).join(" · ");
  return (
    <>
      <span className={`block text-xs font-normal ${muted}`}>{meta}</span>
      <span className="block font-semibold">{item.name}</span>
      {item.status === "assumed_concentration" && (
        <span className={`block text-xs font-normal ${muted}`}>Concentration assumed</span>
      )}
      {item.conflicts.map((line) => (
        <span key={line} className={`block text-xs font-normal ${muted}`}>
          {line}
        </span>
      ))}
    </>
  );
}

function Link({ detail }: { detail?: FragranceDetail }) {
  if (!detail?.url) return null;
  return (
    <a href={detail.url} target="_blank" rel="noopener noreferrer" className="underline">
      Explore on 10ML
    </a>
  );
}

/** Side by side: a table at md and above, a stacked list below. Text comes from note sets only. */
export function FragranceCompareView({
  part,
  details,
}: {
  part: FragrancesPartData;
  details: FragranceDetails;
}) {
  const items = part.items;
  const shown = new Set(items.map((i) => i.id));
  const returned = Array.isArray(details) ? details : null;
  // a list with nothing for any shown item says no more than no list
  const found = returned?.some((d) => shown.has(d.id)) ? returned : null;
  const header = (
    <ul aria-label="Fragrances compared" className="flex flex-col gap-3">
      {items.map((item) => (
        <li key={item.id} className={`rounded-xl border p-3 text-sm ${border}`}>
          <Name item={item} />
        </li>
      ))}
    </ul>
  );

  if (details === "loading") {
    return (
      <div className="flex flex-col gap-3">
        {header}
        <div aria-hidden="true" className="space-y-2">
          <div className="h-4 w-3/4 animate-pulse rounded bg-neutral-100 motion-reduce:animate-none dark:bg-neutral-800" />
          <div className="h-4 w-1/2 animate-pulse rounded bg-neutral-100 motion-reduce:animate-none dark:bg-neutral-800" />
        </div>
        <FragranceCredit />
      </div>
    );
  }

  if (!found) {
    return (
      <div className="flex flex-col gap-3">
        {header}
        <p className="rounded-lg bg-neutral-100 px-3 py-2 text-sm text-neutral-700 dark:bg-neutral-800 dark:text-neutral-300">
          Details are not available right now
        </p>
        <FragranceCredit />
      </div>
    );
  }

  const byId = new Map(found.map((d) => [d.id, d]));
  const cmp = compareNotes(
    items.map((item) => ({
      id: item.id,
      notes: byId.get(item.id)?.notes ?? [],
      accords: byId.get(item.id)?.accords ?? [],
    })),
  );
  const anyNotes = items.some((i) => (byId.get(i.id)?.notes.length ?? 0) > 0);
  const listed = (terms: string[] | undefined): string =>
    terms && terms.length > 0 ? list(terms) : "Not listed";
  type Row = { label: string; cells: (item: FragranceItem) => string };
  const rows: Row[] = [
    ...(cmp.comparable
      ? [{ label: "Notes only this has", cells: (i: FragranceItem) => list(cmp.only[i.id] ?? []) }]
      : anyNotes
        ? [{ label: "Notes", cells: (i: FragranceItem) => listed(byId.get(i.id)?.notes) }]
        : []),
    {
      label: "Accords",
      cells: (i) => listed(byId.get(i.id)?.accords),
    },
    { label: "Projection", cells: (i) => byId.get(i.id)?.projectionLabel ?? "Not listed" },
    { label: "Year", cells: (i) => String(byId.get(i.id)?.year ?? "Not listed") },
  ];
  const shared = [
    ...(cmp.comparable && cmp.shared.length > 0
      ? [{ label: "Shared notes", text: list(cmp.shared) }]
      : []),
    ...(cmp.sharedAccords.length > 0
      ? [{ label: "Shared accords", text: list(cmp.sharedAccords) }]
      : []),
  ];

  return (
    <div className="flex flex-col gap-3">
      {shared.length > 0 && (
        <dl className="flex flex-col gap-2 text-sm md:hidden">
          {shared.map((s) => (
            <div key={s.label}>
              <dt className={`text-xs ${muted}`}>{s.label}</dt>
              <dd>{s.text}</dd>
            </div>
          ))}
        </dl>
      )}
      <div className="flex flex-col gap-3 md:hidden">
        {items.map((item) => (
          <section key={item.id} className={`rounded-xl border p-3 text-sm ${border}`}>
            <h3 className="mb-2">
              <Name item={item} />
            </h3>
            <dl className="flex flex-col gap-2">
              {rows.map((row) => (
                <div key={row.label}>
                  <dt className={`text-xs ${muted}`}>{row.label}</dt>
                  <dd>{row.cells(item)}</dd>
                </div>
              ))}
            </dl>
            <p className="pt-2">
              <Link detail={byId.get(item.id)} />
            </p>
          </section>
        ))}
      </div>
      <table className="hidden w-full table-fixed border-collapse text-left text-sm md:table">
        <caption className="sr-only">Fragrances compared side by side</caption>
        <thead>
          <tr>
            <td className="w-1/4">
              <span className="sr-only">Detail</span>
            </td>
            {items.map((item) => (
              <th scope="col" key={item.id} className={`border-b p-2 align-top ${border}`}>
                <Name item={item} />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {shared.map((s) => (
            <tr key={s.label}>
              <th
                scope="row"
                className={`border-b p-2 align-top text-xs font-normal ${muted} ${border}`}
              >
                {s.label}
              </th>
              <td colSpan={items.length} className={`border-b p-2 ${border}`}>
                {s.text}
              </td>
            </tr>
          ))}
          {rows.map((row) => (
            <tr key={row.label}>
              <th
                scope="row"
                className={`border-b p-2 align-top text-xs font-normal ${muted} ${border}`}
              >
                {row.label}
              </th>
              {items.map((item) => (
                <td key={item.id} className={`border-b p-2 align-top ${border}`}>
                  {row.cells(item)}
                </td>
              ))}
            </tr>
          ))}
          <tr>
            <td />
            {items.map((item) => (
              <td key={item.id} className="p-2">
                <Link detail={byId.get(item.id)} />
              </td>
            ))}
          </tr>
        </tbody>
      </table>
      <FragranceCredit />
    </div>
  );
}

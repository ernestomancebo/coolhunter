"use client";

import Link from "next/link";
import { useState } from "react";
import { DashboardShell } from "@/components/dashboard-shell";
import { buttonClass } from "@/components/ui/button";
import type { ClosetView, GarmentView } from "@/lib/closet";
import type { ClosetController, ClosetState } from "@/lib/closet-controller";
import {
  answered,
  askable,
  garmentNames,
  refused,
  toCheck,
  unanswered,
  VERDICT_LABELS,
  VERDICT_ORDER,
} from "@/lib/closet-groups";
import type { Gap } from "@/lib/dashboard";
import { useCloset } from "@/lib/use-closet";
import { CARDS, ClosetDialogs, GarmentCard, Sends } from "./garment-card";
import { GapList } from "./gap-list";

/** The verdicts, the questions still open, what needs a new photo, and the gaps. */
export function RevealBody({
  state,
  controller,
}: {
  state: ClosetState;
  controller: ClosetController;
}) {
  const { closet, busy, error, notice, sends } = state;
  const { garments } = closet;
  const names = garmentNames(garments);
  const groups = VERDICT_ORDER.map((verdict) => ({
    verdict,
    list: garments.filter((g) => g.judgement?.verdict === verdict),
  })).filter((group) => group.list.length);
  // the first group is open to begin with, and stays the person's to close
  const [first] = useState(groups[0]?.verdict);
  const cards = (list: GarmentView[]) => (
    <ul className={CARDS}>
      {list.map((garment) => (
        <GarmentCard
          key={garment.id}
          garment={garment}
          name={names.get(garment.id)!}
          controller={controller}
          disabled={busy}
        />
      ))}
    </ul>
  );
  const section = (title: string, list: GarmentView[]) =>
    list.length > 0 && (
      <section className="flex flex-col gap-3">
        <h2 className="text-lg font-semibold">{title}</h2>
        {cards(list)}
      </section>
    );
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-6">
      <h1 className="text-2xl font-semibold">
        Your closet · {garments.length} {garments.length === 1 ? "piece" : "pieces"}
      </h1>
      <p role="status" className="text-sm text-muted empty:hidden">
        {notice}
      </p>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <Sends sends={sends} controller={controller} />
      {section("Needs a new photo", garments.filter(refused))}
      {section("Two quick questions", garments.filter(unanswered))}
      {groups.length > 0 && (
        <div className="flex flex-col gap-3">
          {groups.map(({ verdict, list }) => (
            <details key={verdict} open={verdict === first} className="group">
              <summary className="flex min-h-11 cursor-pointer items-center justify-between gap-3 rounded-tile border border-line-strong px-4 font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg">
                <span>{VERDICT_LABELS[verdict]}</span>{" "}
                <span className="text-muted">{list.length}</span>
              </summary>
              <div className="pt-3">{cards(list)}</div>
            </details>
          ))}
        </div>
      )}
      {section(
        "Still being read",
        garments.filter((g) => askable(g) && answered(g) && g.reading === "queued"),
      )}
      <GapList
        gaps={closet.gaps}
        disabled={busy}
        onHide={(role) => void controller.showRole(role, false)}
      />
      <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap">
        <Link href="/closet/add?from=cleanup" className={buttonClass("primary")}>
          Add clothes
        </Link>
        {garments.some(askable) && (
          <Link href="/closet/add?from=cleanup&again=1" className={buttonClass("secondary")}>
            Answer the questions again
          </Link>
        )}
        <Link href="/closet" className={buttonClass("quiet")}>
          My closet
        </Link>
      </div>
      <ClosetDialogs state={state} controller={controller} />
    </div>
  );
}

export function Reveal({
  initial,
  incomplete,
  collapsed,
}: {
  initial: ClosetView;
  incomplete: Gap[] | null;
  collapsed: boolean;
}) {
  const { state, controller } = useCloset(initial);
  return (
    <DashboardShell
      active="closet"
      incomplete={incomplete}
      collapsed={collapsed}
      closet={{ enabled: true, to_check: toCheck(state.closet.garments) }}
    >
      <main className="h-full overflow-y-auto">
        <RevealBody state={state} controller={controller} />
      </main>
    </DashboardShell>
  );
}

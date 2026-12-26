"use client";

import Link from "next/link";
import { DashboardShell } from "@/components/dashboard-shell";
import { Button, buttonClass } from "@/components/ui/button";
import type { ClosetView } from "@/lib/closet";
import type { ClosetController, ClosetState } from "@/lib/closet-controller";
import { garmentNames, toCheck } from "@/lib/closet-groups";
import { ROLE_LABELS } from "@/lib/closet-types";
import type { Gap } from "@/lib/dashboard";
import { useCloset } from "@/lib/use-closet";
import { CARDS, ClosetDialogs, GarmentCard, Sends } from "./garment-card";
import { GapList } from "./gap-list";

/** Every garment with its verdict, the basics looked for, and the pictures. */
export function ClosetBody({
  state,
  controller,
}: {
  state: ClosetState;
  controller: ClosetController;
}) {
  const { closet, busy, error, notice, sends } = state;
  const { garments, roles, keep_pictures: keeping } = closet;
  const names = garmentNames(garments);
  const waiting = toCheck(garments);
  const pictures = keeping === true || (keeping === null && garments.some((g) => g.has_picture));
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap">
        <Link href="/closet/add?from=closet" className={buttonClass("primary")}>
          Add clothes
        </Link>
        {waiting > 0 && (
          <Link href="/closet/add?from=closet" className={buttonClass("secondary")}>
            Check what we found
          </Link>
        )}
        {garments.length > 0 && (
          <Link href="/closet/cleanup" className={buttonClass("secondary")}>
            Closet cleanup
          </Link>
        )}
      </div>
      <p role="status" className="text-sm text-muted empty:hidden">
        {notice}
      </p>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <Sends sends={sends} controller={controller} />
      {garments.length === 0 && !sends.length ? (
        <p className="text-sm text-muted">
          No clothes yet. Add some to see what stays and what goes.
        </p>
      ) : (
        <ul className={CARDS}>
          {garments.map((garment) => (
            <GarmentCard
              key={garment.id}
              garment={garment}
              name={names.get(garment.id)!}
              controller={controller}
              disabled={busy}
              manage
            />
          ))}
        </ul>
      )}
      <GapList
        gaps={closet.gaps}
        disabled={busy}
        onHide={(role) => void controller.showRole(role, false)}
      />
      {Object.keys(roles).length > 0 && (
        <section className="flex flex-col gap-3">
          <h2 className="text-lg font-semibold">Basics to look for</h2>
          <p className="text-sm text-muted">Tap one to start or stop looking for it.</p>
          <div className="flex flex-wrap gap-2">
            {Object.entries(roles).map(([role, shown]) => (
              <Button
                key={role}
                variant={shown ? "primary" : "secondary"}
                aria-pressed={shown}
                disabled={busy}
                onClick={() => void controller.showRole(role, !shown)}
              >
                {ROLE_LABELS[role] ?? role}
              </Button>
            ))}
          </div>
        </section>
      )}
      {pictures && (
        <section className="flex flex-col items-start gap-3">
          <h2 className="text-lg font-semibold">Pictures</h2>
          <Button
            variant="danger-quiet"
            disabled={busy}
            onClick={() => controller.open({ kind: "pictures-off" })}
          >
            Turn pictures off
          </Button>
        </section>
      )}
      <ClosetDialogs state={state} controller={controller} />
    </div>
  );
}

export function ClosetPage({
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
        <header className="flex items-center border-b border-line px-4 py-2">
          <h1 className="text-lg font-semibold">My closet</h1>
        </header>
        <ClosetBody state={state} controller={controller} />
      </main>
    </DashboardShell>
  );
}

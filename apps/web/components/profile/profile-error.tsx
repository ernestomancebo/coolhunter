"use client";

import { buttonClass } from "@/components/ui/button";
import { useRouter } from "next/navigation";
import { useTransition } from "react";
import { DashboardShell } from "@/components/dashboard-shell";
import type { ClosetStatus } from "@/lib/closet";

/** My Profile when the profile could not be read: says so and offers a retry, never a redirect. */
export function ProfileLoadError({
  onRetry,
  pending = false,
  collapsed = false,
  closet,
}: {
  onRetry(): void;
  pending?: boolean;
  collapsed?: boolean;
  closet?: ClosetStatus;
}) {
  return (
    <DashboardShell active="profile" incomplete={null} collapsed={collapsed} closet={closet}>
      <main className="mx-auto flex max-w-xl flex-col items-start gap-4 px-4 py-10">
        <h1 className="text-lg font-semibold">My Profile</h1>
        <p role="alert" className="text-sm text-fg">
          We couldn&apos;t load your profile. Check your connection and try again.
        </p>
        <button
          type="button"
          disabled={pending}
          onClick={onRetry}
          className={buttonClass("primary")}
        >
          {pending ? "Retrying..." : "Try again"}
        </button>
      </main>
    </DashboardShell>
  );
}

/** The error with its retry wired to a fresh server render of the page. */
export function ProfileLoadErrorPage({
  collapsed = false,
  closet,
}: {
  collapsed?: boolean;
  closet?: ClosetStatus;
}) {
  const router = useRouter();
  const [pending, start] = useTransition();
  return (
    <ProfileLoadError
      pending={pending}
      collapsed={collapsed}
      closet={closet}
      onRetry={() => start(() => router.refresh())}
    />
  );
}

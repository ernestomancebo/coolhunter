"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";
import { DashboardShell } from "@/components/dashboard-shell";

/** My Profile when the profile could not be read: says so and offers a retry, never a redirect. */
export function ProfileLoadError({
  onRetry,
  pending = false,
}: {
  onRetry(): void;
  pending?: boolean;
}) {
  return (
    <DashboardShell active="profile" incomplete={null}>
      <main className="mx-auto flex max-w-xl flex-col items-start gap-4 px-4 py-10">
        <h1 className="text-lg font-semibold">My Profile</h1>
        <p role="alert" className="text-sm text-neutral-800 dark:text-neutral-200">
          We couldn&apos;t load your profile. Check your connection and try again.
        </p>
        <button
          type="button"
          disabled={pending}
          onClick={onRetry}
          className="rounded-xl bg-neutral-900 px-4 py-2 text-sm font-medium text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:opacity-40 dark:bg-neutral-100 dark:text-neutral-900 dark:focus-visible:outline-neutral-100"
        >
          {pending ? "Retrying..." : "Try again"}
        </button>
      </main>
    </DashboardShell>
  );
}

/** The error with its retry wired to a fresh server render of the page. */
export function ProfileLoadErrorPage() {
  const router = useRouter();
  const [pending, start] = useTransition();
  return <ProfileLoadError pending={pending} onRetry={() => start(() => router.refresh())} />;
}

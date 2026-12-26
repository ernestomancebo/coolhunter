"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTransition } from "react";
import { Button, buttonClass } from "@/components/ui/button";

/** The closet could not be read: says so and offers a retry, never a redirect. */
export function ClosetLoadError({
  returnTo,
  title = "Add clothes",
}: {
  returnTo: string;
  title?: string;
}) {
  const router = useRouter();
  const [pending, start] = useTransition();
  return (
    <main className="mx-auto flex max-w-xl flex-col items-start gap-4 px-4 py-10">
      <h1 className="text-lg font-semibold">{title}</h1>
      <p role="alert" className="text-sm text-fg">
        We couldn&apos;t load your closet. Check your connection and try again.
      </p>
      <Button variant="primary" disabled={pending} onClick={() => start(() => router.refresh())}>
        {pending ? "Retrying..." : "Try again"}
      </Button>
      <Link href={returnTo} className={buttonClass("quiet")}>
        Go back
      </Link>
    </main>
  );
}

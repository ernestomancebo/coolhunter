"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";
import { Button } from "@/components/ui/button";

/** The closet could not be read: says so and offers a retry, never a redirect. */
export function ClosetLoadError() {
  const router = useRouter();
  const [pending, start] = useTransition();
  return (
    <main className="mx-auto flex max-w-xl flex-col items-start gap-4 px-4 py-10">
      <h1 className="text-lg font-semibold">Add clothes</h1>
      <p role="alert" className="text-sm text-fg">
        We couldn&apos;t load your closet. Check your connection and try again.
      </p>
      <Button variant="primary" disabled={pending} onClick={() => start(() => router.refresh())}>
        {pending ? "Retrying..." : "Try again"}
      </Button>
    </main>
  );
}

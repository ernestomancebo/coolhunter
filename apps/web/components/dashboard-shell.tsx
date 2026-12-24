"use client";

import { motion } from "motion/react";
import Link from "next/link";
import type { ReactNode } from "react";
import { AttentionDot } from "@/components/ui/attention-dot";
import { type Gap, missingLabel } from "@/lib/dashboard";

const link =
  "relative flex items-center gap-2 rounded-lg px-3 py-2 text-sm text-neutral-800 hover:bg-neutral-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 aria-[current=page]:bg-neutral-100 aria-[current=page]:font-semibold dark:text-neutral-200 dark:hover:bg-neutral-800 dark:aria-[current=page]:bg-neutral-800 dark:focus-visible:outline-neutral-100";

/**
 * The sign on My Profile when something is waiting: a thin ring that pulses out from the item's
 * border three times, and the amber dot beside the label, which stays. Reduced motion
 * (MotionConfig) turns the pulse off; the dot remains.
 */
function IncompleteSign() {
  return (
    <>
      <motion.span
        data-incomplete-ring=""
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 rounded-lg border border-signal"
        initial={{ opacity: 0.9, scale: 1 }}
        animate={{ opacity: 0, scale: 1.06 }}
        transition={{ duration: 1.6, ease: "easeOut", repeat: 2, repeatDelay: 0.4 }}
      />
      <AttentionDot data-incomplete-dot="" />
    </>
  );
}

/**
 * The sidebar (Chat, My Profile, the conversation list) around a page. `incomplete` is the missing items
 * from `incompleteFor`; a non-empty list puts the dot on My Profile and names the items in its label.
 * The conversation list needs the chat runtime, so the page that has one passes it in. Known limitation:
 * /profile passes none. The chat picks a thread through client state in the assistant-ui runtime, so a
 * list on /profile could not open a conversation; moving the runtime to a shared layout would change the chat.
 */
export function DashboardShell({
  active,
  incomplete,
  conversations,
  children,
}: {
  active: "chat" | "profile";
  incomplete: Gap[] | null;
  conversations?: ReactNode;
  children?: ReactNode;
}) {
  const missing = incomplete && incomplete.length > 0 ? incomplete : null;
  return (
    <div className="grid h-dvh grid-rows-[auto_minmax(0,1fr)] md:grid-cols-[16rem_minmax(0,1fr)] md:grid-rows-1">
      <nav
        aria-label="Dashboard"
        className="flex flex-col gap-1 overflow-y-auto border-b border-neutral-200 p-3 md:border-r md:border-b-0 dark:border-neutral-800"
      >
        <div className="flex gap-1 md:flex-col">
          <Link href="/chat" className={link} aria-current={active === "chat" ? "page" : undefined}>
            Chat
          </Link>
          <Link
            href="/profile"
            className={link}
            aria-current={active === "profile" ? "page" : undefined}
            aria-label={missing ? `My Profile, incomplete: ${missingLabel(missing)}` : undefined}
          >
            My Profile
            {missing && <IncompleteSign />}
          </Link>
        </div>
        {conversations && (
          <div role="group" aria-label="Conversations" className="mt-3 hidden md:block">
            {conversations}
          </div>
        )}
      </nav>
      <div className="min-h-0 min-w-0">{children}</div>
    </div>
  );
}

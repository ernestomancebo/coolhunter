"use client";

import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { type ReactNode, useId, useState } from "react";
import { Modal } from "@/components/modal";
import { AttentionDot } from "@/components/ui/attention-dot";
import { ChatCircle, UserCircle } from "@/components/profile/icons";
import { Button } from "@/components/ui/button";
import { type Gap, missingLabel } from "@/lib/dashboard";
import { NAV_ITEMS, type NavKey } from "@/lib/nav";

const NAV_ICONS = { chat: ChatCircle, profile: UserCircle } as const;

const link =
  "relative flex min-h-11 items-center gap-2 rounded-tile px-3 py-2 text-sm text-fg hover:bg-raised focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg aria-[current=page]:bg-fg aria-[current=page]:font-semibold aria-[current=page]:text-bg";

/**
 * Existing conversations on small screens, where the sidebar column is a single row: a Chats
 * button opens them in a dialog, and picking, starting or leaving one closes it. Deleting stays open.
 */
function MobileConversations({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const titleId = useId();
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-haspopup="dialog"
        className={`${link} md:hidden`}
      >
        Chats
      </button>
      <AnimatePresence>
        {open && (
          <Modal labelledBy={titleId} onClose={() => setOpen(false)}>
            <div className="flex max-h-[80dvh] flex-col gap-4 p-4">
              <div className="flex items-center justify-between gap-4">
                <h2 id={titleId} className="text-xl font-semibold">
                  Conversations
                </h2>
                <Button size="sm" onClick={() => setOpen(false)}>
                  Close
                </Button>
              </div>
              {/* biome-ignore lint/a11y/useKeyWithClickEvents: the buttons inside carry the keyboard path */}
              <div
                className="min-h-0 overflow-y-auto"
                onClick={(event) => {
                  const button = (event.target as HTMLElement).closest("button");
                  if (button && !button.getAttribute("aria-label")?.startsWith("Delete"))
                    setOpen(false);
                }}
              >
                {children}
              </div>
            </div>
          </Modal>
        )}
      </AnimatePresence>
    </>
  );
}

/**
 * The sign on My Profile when something is waiting: a thin ring that pulses out from the item's
 * border for as long as something is missing, and the amber dot beside the label, which stays. Reduced motion
 * (MotionConfig) turns the pulse off; the dot remains.
 */
function IncompleteSign() {
  return (
    <>
      <motion.span
        data-incomplete-ring=""
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 rounded-tile border border-signal"
        initial={{ opacity: 0.9, scale: 1 }}
        animate={{ opacity: 0, scale: 1.06 }}
        transition={{
          duration: 1.6,
          ease: "easeOut",
          repeat: Number.POSITIVE_INFINITY,
          repeatDelay: 0.8,
        }}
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
  active: NavKey;
  incomplete: Gap[] | null;
  conversations?: ReactNode;
  children?: ReactNode;
}) {
  const missing = incomplete && incomplete.length > 0 ? incomplete : null;
  return (
    <div className="grid h-dvh grid-rows-[auto_minmax(0,1fr)] md:grid-cols-[16rem_minmax(0,1fr)] md:grid-rows-1">
      <nav
        aria-label="Dashboard"
        className="flex flex-col gap-1 overflow-y-auto border-b border-line p-3 md:border-r md:border-b-0"
      >
        <div className="flex gap-1 md:flex-col">
          {NAV_ITEMS.map(({ key, label, href }) => {
            const Icon = NAV_ICONS[key];
            const flagged = key === "profile" && missing;
            return (
              <Link
                key={key}
                href={href}
                className={link}
                aria-current={active === key ? "page" : undefined}
                aria-label={flagged ? `${label}, incomplete: ${missingLabel(missing)}` : undefined}
              >
                <Icon size={20} aria-hidden="true" />
                {label}
                {flagged && <IncompleteSign />}
              </Link>
            );
          })}
          {conversations && <MobileConversations>{conversations}</MobileConversations>}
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

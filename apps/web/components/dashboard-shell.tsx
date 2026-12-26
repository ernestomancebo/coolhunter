"use client";

import { UserButton } from "@clerk/nextjs";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { Modal } from "@/components/modal";
import { AttentionDot } from "@/components/ui/attention-dot";
import {
  ChatCircle,
  CoatHanger,
  Plus,
  SidebarSimple,
  UserCircle,
} from "@/components/profile/icons";
import { Button } from "@/components/ui/button";
import type { ClosetStatus } from "@/lib/closet";
import { type Gap, missingLabel } from "@/lib/dashboard";
import { type NavKey, navItems } from "@/lib/nav";
import { sidebarCookie } from "@/lib/sidebar";

// Clerk lays the name out before the avatar; flex-row-reverse (important, to beat Clerk's own style; the DOM is name then avatar and Clerk's direction is already row) puts the
// avatar first so it keeps its x when the rail expands. The name never shows on phones, where the
// collapsed flag means nothing and the row must fit at 320px.
const USER_BUTTON_APPEARANCE = {
  elements: {
    userButtonBox: "flex-row-reverse! gap-2!",
    userButtonOuterIdentifier: "max-md:hidden!",
  },
};
const NAV_ID = "dashboard-sidebar";
const NAV_ICONS = { chat: ChatCircle, closet: CoatHanger, profile: UserCircle } as const;

// Same horizontal padding in both states: on desktop the nav is p-2 inside a 64px rail with a 1px
// border, so the content box is 47px and px-[13.5px] centres a 20px icon in it (13.5 + 20 + 13.5).
// Nothing moves when the rail narrows; the label fades and is clipped. Phones use tighter padding
// so the single row fits at 320px.
const link =
  "relative flex min-h-11 items-center gap-1.5 rounded-tile px-2 py-2 text-sm md:gap-2 md:px-[13.5px] text-sm text-fg hover:bg-raised focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg aria-[current=page]:bg-fg aria-[current=page]:font-semibold aria-[current=page]:text-bg";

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
function IncompleteSign({ collapsed }: { collapsed: boolean }) {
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
      <AttentionDot
        data-incomplete-dot=""
        className={collapsed ? "md:absolute md:top-2 md:left-7" : undefined}
      />
    </>
  );
}

/**
 * The sidebar (Chat, Closet while it is on, My Profile, the conversation list) around a page.
 * `closet` puts a mark on Closet when garments wait to be checked. `incomplete` is the missing items
 * from `incompleteFor`; a non-empty list puts the dot on My Profile and names the items in its label.
 * The conversation list needs the chat runtime, so the page that has one passes it in. Known limitation:
 * /profile passes none. The chat picks a thread through client state in the assistant-ui runtime, so a
 * list on /profile could not open a conversation; moving the runtime to a shared layout would change the chat.
 */
export function DashboardShell({
  active,
  incomplete,
  conversations,
  newChat,
  closet,
  collapsed: initiallyCollapsed = false,
  children,
}: {
  active: NavKey;
  incomplete: Gap[] | null;
  conversations?: ReactNode;
  /** New chat for the collapsed rail; needs the chat runtime, so the chat page passes it. Without it the rail links to /chat. */
  newChat?: ReactNode;
  closet?: ClosetStatus;
  /** The stored state, read from the cookie by the server page; the toggle changes it from there. */
  collapsed?: boolean;
  children?: ReactNode;
}) {
  const [collapsed, setCollapsed] = useState(initiallyCollapsed);
  // The conversation list is mounted only once the rail has finished widening, so it is never
  // squeezed into a column that is still growing; it leaves at once on collapse.
  const [listShown, setListShown] = useState(!initiallyCollapsed);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  const toggle = () => {
    const next = !collapsed;
    setCollapsed(next);
    document.cookie = sidebarCookie(next);
    clearTimeout(timer.current);
    if (next) setListShown(false);
    else {
      const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      timer.current = setTimeout(() => setListShown(true), still ? 0 : 250);
    }
  };
  const missing = incomplete && incomplete.length > 0 ? incomplete : null;
  const toCheck = closet?.enabled ? closet.to_check : 0;
  // with a fourth item a narrow phone has no room for the icons
  const narrow = closet?.enabled ? " max-[26rem]:px-1.5" : "";
  return (
    <div className="grid h-dvh grid-rows-[auto_minmax(0,1fr)] md:grid-cols-[auto_minmax(0,1fr)] md:grid-rows-1">
      <nav
        aria-label="Dashboard"
        id={NAV_ID}
        data-collapsed={collapsed ? "true" : "false"}
        className={`flex gap-1 max-md:items-center md:flex-col overflow-y-auto border-b border-line p-2 md:overflow-x-hidden md:border-r md:border-b-0 md:motion-safe:transition-[width] md:motion-safe:duration-[250ms] md:motion-safe:ease-in-out ${collapsed ? "md:w-16" : "md:w-64"}`}
      >
        <button
          type="button"
          onClick={toggle}
          aria-expanded={!collapsed}
          aria-controls={NAV_ID}
          aria-label="Sidebar"
          title="Sidebar"
          className={`${link} max-md:hidden`}
        >
          <SidebarSimple
            size={20}
            aria-hidden="true"
            className={`shrink-0 motion-safe:transition-transform motion-safe:duration-[250ms] ${collapsed ? "rotate-180" : ""}`}
          />
        </button>
        <div className="flex gap-1 md:flex-col">
          {navItems(closet?.enabled ?? false).map(({ key, label, href }) => {
            const Icon = NAV_ICONS[key];
            const flagged = key === "profile" && missing;
            const marked = key === "closet" && toCheck > 0;
            const name = flagged
              ? `${label}, incomplete: ${missingLabel(missing)}`
              : marked
                ? `${label}, ${toCheck} ${toCheck === 1 ? "garment" : "garments"} to check`
                : undefined;
            return (
              <Link
                key={key}
                href={href}
                className={`${link}${narrow}`}
                title={collapsed ? label : undefined}
                aria-current={active === key ? "page" : undefined}
                aria-label={name}
              >
                <Icon
                  size={20}
                  aria-hidden="true"
                  className={`shrink-0${narrow ? " max-[26rem]:hidden" : ""}`}
                />
                <span
                  className={`min-w-0 overflow-hidden whitespace-nowrap motion-safe:transition-opacity motion-safe:duration-[250ms] ${collapsed ? "md:opacity-0" : ""}`}
                >
                  {label}
                </span>
                {flagged && <IncompleteSign collapsed={collapsed} />}
                {marked && (
                  <AttentionDot
                    data-closet-dot=""
                    className={collapsed ? "md:absolute md:top-2 md:left-7" : undefined}
                  />
                )}
              </Link>
            );
          })}
          {conversations && <MobileConversations>{conversations}</MobileConversations>}
          {collapsed && (
            <div className="max-md:hidden">
              {newChat ?? (
                <Link href="/chat" aria-label="New chat" title="New chat" className={link}>
                  <Plus size={20} aria-hidden="true" className="shrink-0" />
                </Link>
              )}
            </div>
          )}
        </div>
        {conversations && listShown && !collapsed && (
          <div role="group" aria-label="Conversations" className="mt-3 hidden md:block">
            {conversations}
          </div>
        )}
        <div className="flex min-h-11 items-center whitespace-nowrap max-md:ml-auto max-md:px-0 md:mt-auto md:px-[9.5px]">
          <UserButton showName={!collapsed} appearance={USER_BUTTON_APPEARANCE} />
        </div>
      </nav>
      <div className="min-h-0 min-w-0">{children}</div>
    </div>
  );
}

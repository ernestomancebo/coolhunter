"use client";

import { ThreadListPrimitive } from "@assistant-ui/react";
import { Plus } from "@/components/profile/icons";

/** New chat as an icon, for the collapsed rail. Needs the chat runtime, so only the chat page renders it. */
export function NewChatButton() {
  return (
    <ThreadListPrimitive.Root>
      <ThreadListPrimitive.New
        aria-label="New chat"
        title="New chat"
        className="relative flex min-h-11 w-full items-center justify-center rounded-tile text-sm text-fg hover:bg-raised focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg"
      >
        <Plus size={20} aria-hidden="true" />
      </ThreadListPrimitive.New>
    </ThreadListPrimitive.Root>
  );
}

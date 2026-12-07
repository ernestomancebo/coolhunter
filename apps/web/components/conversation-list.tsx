"use client";

import { ThreadListItemPrimitive, ThreadListPrimitive } from "@assistant-ui/react";

export function ConversationList() {
  return (
    <ThreadListPrimitive.Root className="flex flex-col gap-1">
      <ThreadListPrimitive.New className="mb-2 rounded-lg border border-neutral-300 px-3 py-2 text-left text-sm dark:border-neutral-700">
        New conversation
      </ThreadListPrimitive.New>
      <ThreadListPrimitive.Items>
        {() => (
          <ThreadListItemPrimitive.Root className="group flex items-center gap-1 rounded-lg text-sm data-[active]:bg-neutral-100 dark:data-[active]:bg-neutral-800">
            <ThreadListItemPrimitive.Trigger className="flex-1 truncate px-3 py-2 text-left">
              <ThreadListItemPrimitive.Title fallback="New conversation" />
            </ThreadListItemPrimitive.Trigger>
            <ThreadListItemPrimitive.Delete
              className="px-2 py-2 text-neutral-500 hover:text-red-700"
              aria-label="Delete this conversation"
            >
              Delete
            </ThreadListItemPrimitive.Delete>
          </ThreadListItemPrimitive.Root>
        )}
      </ThreadListPrimitive.Items>
    </ThreadListPrimitive.Root>
  );
}

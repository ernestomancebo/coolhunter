"use client";

import { ThreadListItemPrimitive, ThreadListPrimitive } from "@assistant-ui/react";
import { AnimatePresence } from "motion/react";
import { useRef, useState } from "react";
import { buttonClass } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

/** One conversation. Delete asks first; the primitive's own button does the work once confirmed. */
function Item() {
  const [asking, setAsking] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const remove = useRef<HTMLButtonElement>(null);
  return (
    <ThreadListItemPrimitive.Root className="group flex items-center gap-1 rounded-tile text-sm data-[active]:bg-raised">
      <ThreadListItemPrimitive.Trigger className="min-h-11 flex-1 truncate rounded-tile px-3 py-2 text-left focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-fg">
        <ThreadListItemPrimitive.Title fallback="New conversation" />
      </ThreadListItemPrimitive.Trigger>
      <button
        ref={trigger}
        type="button"
        aria-label="Delete this conversation"
        onClick={() => setAsking(true)}
        className="min-h-11 rounded-tile px-3 py-2 text-muted hover:text-danger focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-fg"
      >
        Delete
      </button>
      <ThreadListItemPrimitive.Delete ref={remove} hidden tabIndex={-1} aria-hidden="true" />
      <AnimatePresence>
        {asking && (
          <ConfirmDialog
            tone="danger"
            title="Delete this conversation?"
            confirmLabel="Delete"
            cancelLabel="Keep it"
            returnFocus={trigger}
            onCancel={() => setAsking(false)}
            onConfirm={() => {
              setAsking(false);
              remove.current?.click();
            }}
          >
            The messages and the searches in it are removed. This cannot be undone.
          </ConfirmDialog>
        )}
      </AnimatePresence>
    </ThreadListItemPrimitive.Root>
  );
}

export function ConversationList() {
  return (
    <ThreadListPrimitive.Root className="flex flex-col gap-1">
      <ThreadListPrimitive.New className={`${buttonClass("secondary")} mb-2 w-full justify-start`}>
        New conversation
      </ThreadListPrimitive.New>
      <ThreadListPrimitive.Items>{() => <Item />}</ThreadListPrimitive.Items>
    </ThreadListPrimitive.Root>
  );
}

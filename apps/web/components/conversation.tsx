"use client";

import {
  AttachmentPrimitive,
  ComposerPrimitive,
  ErrorPrimitive,
  MessagePartPrimitive,
  MessagePrimitive,
  ThreadPrimitive,
} from "@assistant-ui/react";
import { DATA_PARTS } from "./data-parts";
import { SearchResultsProvider } from "./search-results-context";
import { SearchResultsPanel } from "./search-results-panel";

function Text() {
  return (
    <p className="whitespace-pre-wrap">
      <MessagePartPrimitive.Text />
    </p>
  );
}

const PARTS = { Text, data: DATA_PARTS };

function UserMessage() {
  return (
    <MessagePrimitive.Root className="ml-auto max-w-[80%] rounded-2xl bg-neutral-100 px-4 py-2 dark:bg-neutral-800">
      <MessagePrimitive.Attachments>
        {({ attachment }) => <p className="text-xs text-neutral-500">Photo: {attachment.name}</p>}
      </MessagePrimitive.Attachments>
      <MessagePrimitive.Parts components={PARTS} />
    </MessagePrimitive.Root>
  );
}

function AssistantMessage() {
  return (
    <MessagePrimitive.Root className="max-w-[90%]">
      <MessagePrimitive.Parts components={PARTS} />
      <MessagePrimitive.Error>
        <ErrorPrimitive.Root
          role="alert"
          className="mt-2 rounded border border-red-300 p-2 text-sm text-red-700"
        >
          <ErrorPrimitive.Message />
        </ErrorPrimitive.Root>
      </MessagePrimitive.Error>
    </MessagePrimitive.Root>
  );
}

function Composer() {
  return (
    <ComposerPrimitive.Root className="flex flex-col gap-2 rounded-2xl border border-neutral-300 p-2 dark:border-neutral-700">
      <ComposerPrimitive.Attachments>
        {({ attachment }) => (
          <AttachmentPrimitive.Root className="flex items-center gap-2 text-sm">
            <span>
              Photo: <AttachmentPrimitive.Name />
            </span>
            <AttachmentPrimitive.Remove
              className="rounded px-1 underline"
              aria-label={`Remove ${attachment.name}`}
            >
              Remove
            </AttachmentPrimitive.Remove>
          </AttachmentPrimitive.Root>
        )}
      </ComposerPrimitive.Attachments>
      <div className="flex items-end gap-2">
        <ComposerPrimitive.AddAttachment
          className="rounded-lg border border-neutral-300 px-3 py-2 text-sm dark:border-neutral-700"
          aria-label="Add a photo"
        >
          Photo
        </ComposerPrimitive.AddAttachment>
        <ComposerPrimitive.Input
          rows={1}
          autoFocus
          data-composer-input=""
          aria-label="Message the shopper"
          placeholder="Tell me your sizes, or ask for a colour study"
          className="max-h-40 flex-1 resize-none bg-transparent px-2 py-2 outline-none"
        />
        <ThreadPrimitive.If running={false}>
          <ComposerPrimitive.Send className="rounded-lg bg-neutral-900 px-3 py-2 text-sm text-white disabled:opacity-40 dark:bg-neutral-100 dark:text-neutral-900">
            Send
          </ComposerPrimitive.Send>
        </ThreadPrimitive.If>
        <ThreadPrimitive.If running>
          <ComposerPrimitive.Cancel className="rounded-lg border border-neutral-300 px-3 py-2 text-sm">
            Stop
          </ComposerPrimitive.Cancel>
        </ThreadPrimitive.If>
      </div>
    </ComposerPrimitive.Root>
  );
}

/**
 * The chat and, beside it on desktop (over it on mobile), the results workspace. The chat keeps
 * its own scroll and the composer while the panel is open.
 */
export function Conversation() {
  return (
    <SearchResultsProvider>
      <div className="flex h-full min-h-0">
        <Thread />
        <SearchResultsPanel />
      </div>
    </SearchResultsProvider>
  );
}

function Thread() {
  return (
    <ThreadPrimitive.Root className="flex h-full min-w-0 flex-1 flex-col">
      <ThreadPrimitive.Viewport
        className="flex flex-1 flex-col gap-4 overflow-y-auto px-4 py-6"
        aria-live="polite"
      >
        <ThreadPrimitive.Empty>
          <div className="m-auto max-w-md text-center text-neutral-600 dark:text-neutral-400">
            <h2 className="mb-2 text-lg font-semibold text-neutral-900 dark:text-neutral-100">
              Your personal shopper
            </h2>
            <p>
              Tell me your sizes and budget, or ask for a colour study to find your season. Say
              &ldquo;forget me&rdquo; to delete everything.
            </p>
          </div>
        </ThreadPrimitive.Empty>
        <ThreadPrimitive.Messages>
          {({ message }) => (message.role === "user" ? <UserMessage /> : <AssistantMessage />)}
        </ThreadPrimitive.Messages>
      </ThreadPrimitive.Viewport>
      <div className="px-4 pb-4">
        <Composer />
      </div>
    </ThreadPrimitive.Root>
  );
}

"use client";

import {
  AttachmentPrimitive,
  ComposerPrimitive,
  ErrorPrimitive,
  MessagePartPrimitive,
  MessagePrimitive,
  ThreadPrimitive,
  useAuiState,
} from "@assistant-ui/react";
import type { TextMessagePartComponent } from "@assistant-ui/react";
import { ChatEmptyState } from "./chat/chat-empty-state";
import { DATA_PARTS } from "./data-parts";
import { SearchResultsProvider } from "./search-results-context";
import { SearchResultsPanel } from "./search-results-panel";
import type { ProfileProgress } from "@/lib/profile-progress";
import { buttonClass } from "./ui/button";
import { ImageSquare } from "./profile/icons";
import { Markdown } from "./ui/markdown";

function Text() {
  return (
    <p className="whitespace-pre-wrap">
      <MessagePartPrimitive.Text />
    </p>
  );
}

/** The shopper's text: paragraphs, lists and bold are drawn, never shown as asterisks. */
const ShopperText: TextMessagePartComponent = ({ text }) => <Markdown text={text} />;

const PARTS = { Text, data: DATA_PARTS };
const SHOPPER_PARTS = { Text: ShopperText, data: DATA_PARTS };

function UserMessage() {
  return (
    <MessagePrimitive.Root className="ml-auto max-w-[80%] rounded-card bg-raised px-4 py-3">
      <MessagePrimitive.Attachments>
        {({ attachment }) => <p className="text-xs text-muted">Photo: {attachment.name}</p>}
      </MessagePrimitive.Attachments>
      <MessagePrimitive.Parts components={PARTS} />
    </MessagePrimitive.Root>
  );
}

function AssistantMessage() {
  return (
    <MessagePrimitive.Root className="max-w-[90%]">
      <MessagePrimitive.Parts components={SHOPPER_PARTS} />
      <MessagePrimitive.Error>
        <ErrorPrimitive.Root
          role="alert"
          className="mt-2 rounded-tile border border-danger bg-danger-soft p-3 text-sm text-danger"
        >
          <ErrorPrimitive.Message />
        </ErrorPrimitive.Root>
      </MessagePrimitive.Error>
    </MessagePrimitive.Root>
  );
}

function Composer() {
  return (
    <ComposerPrimitive.Root className="flex flex-col gap-2 rounded-card border border-line-strong p-2">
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
          className={buttonClass("secondary", "sm")}
          aria-label="Add a photo"
        >
          <ImageSquare size={20} className="shrink-0" />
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
          <ComposerPrimitive.Send className={buttonClass("primary", "sm")}>
            Send
          </ComposerPrimitive.Send>
        </ThreadPrimitive.If>
        <ThreadPrimitive.If running>
          <ComposerPrimitive.Cancel className={buttonClass("secondary", "sm")}>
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
export function Conversation({
  progress,
  prompts,
}: {
  progress: ProfileProgress | null;
  prompts: string[];
}) {
  return (
    <SearchResultsProvider>
      <div className="flex h-full min-h-0">
        <Thread progress={progress} prompts={prompts} />
        <SearchResultsPanel />
      </div>
    </SearchResultsProvider>
  );
}

/** The current conversation's title, one quiet line; nothing for a new conversation. */
function ThreadTitle() {
  const title = useAuiState((s) => s.threadListItem.title);
  if (!title) return null;
  return <p className="truncate px-4 pt-3 text-sm text-muted">{title}</p>;
}

function Thread({ progress, prompts }: { progress: ProfileProgress | null; prompts: string[] }) {
  return (
    <ThreadPrimitive.Root className="flex h-full min-w-0 flex-1 flex-col">
      <ThreadTitle />
      <ThreadPrimitive.Viewport
        className="flex flex-1 flex-col gap-4 overflow-y-auto px-4 py-6"
        aria-live="polite"
      >
        <ThreadPrimitive.Empty>
          <ChatEmptyState progress={progress} prompts={prompts} />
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

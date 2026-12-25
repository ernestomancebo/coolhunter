/**
 * The conversation list and each conversation's history, backed by the shopper API through
 * this app's /api/conversations routes. The API stores every turn itself (POST
 * /v1/chat), so the history adapter only loads; appends are no-ops.
 */
import type {
  RemoteThreadListAdapter,
  ThreadHistoryAdapter,
  ThreadMessage,
} from "@assistant-ui/react";
import type { UIMessage } from "ai";
import { createAssistantStream } from "assistant-stream";

export type ApiConversation = {
  id: string;
  title: string | null;
  status: "regular" | "archived";
  created_at: string;
  updated_at: string;
};

export const TITLE_MAX = 60;

type Fetch = typeof fetch;
type RemoteThreadMetadata = Awaited<ReturnType<RemoteThreadListAdapter["fetch"]>>;

async function json<T>(response: Response): Promise<T> {
  if (!response.ok) throw new Error(`the shopper answered ${response.status}`);
  return (await response.json()) as T;
}

async function ok(response: Response): Promise<void> {
  if (!response.ok && response.status !== 404) {
    throw new Error(`the shopper answered ${response.status}`);
  }
}

export function toMetadata(conversation: ApiConversation): RemoteThreadMetadata {
  return {
    remoteId: conversation.id,
    status: conversation.status,
    title: conversation.title ?? undefined,
    lastMessageAt: new Date(conversation.updated_at),
  };
}

/** A short title from the first thing the user wrote, or none. */
export function titleFrom(messages: readonly ThreadMessage[]): string | undefined {
  for (const message of messages) {
    if (message.role !== "user") continue;
    for (const part of message.content) {
      if (part.type !== "text") continue;
      const text = part.text.replace(/\s+/g, " ").trim();
      if (!text) continue;
      return text.length > TITLE_MAX ? `${text.slice(0, TITLE_MAX - 1).trimEnd()}…` : text;
    }
  }
  return undefined;
}

/**
 * The title a user typed, ready to store: whitespace collapsed, trimmed, clipped to TITLE_MAX
 * (no ellipsis). Null when there is nothing to save: empty, or the same as the current title.
 */
export function normalizeTitle(input: string, current: string): string | null {
  const title = input.replace(/\s+/g, " ").trim().slice(0, TITLE_MAX).trimEnd();
  if (!title || title === current) return null;
  return title;
}

/** Whether closing the title editor should put focus back on the pencil. */
export function shouldRefocusPencil(
  how: "enter" | "escape" | "blur",
  focusIsOnBody: boolean,
): boolean {
  return how === "blur" ? focusIsOnBody : true;
}

function conversationUrl(id: string, suffix = ""): string {
  return `/api/conversations/${encodeURIComponent(id)}${suffix}`;
}

function patch(fetchImpl: Fetch, id: string, change: object): Promise<Response> {
  return fetchImpl(conversationUrl(id), {
    method: "PATCH",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(change),
  });
}

export function shopperConversationList(
  fetchImpl: Fetch = (...args) => fetch(...args),
): RemoteThreadListAdapter {
  const list = async () => {
    const body = await json<{ conversations: ApiConversation[] }>(
      await fetchImpl("/api/conversations"),
    );
    // assistant-ui's adapter names the list `threads`
    return { threads: body.conversations.map(toMetadata) };
  };
  return {
    storeKey: "coolhunter-shopper",
    list,
    async initialize() {
      // the API picks the id; the chat then posts under it
      const response = await fetchImpl("/api/conversations", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: "{}",
      });
      const conversation = await json<ApiConversation>(response);
      return { remoteId: conversation.id, externalId: undefined };
    },
    async rename(remoteId, title) {
      await ok(await patch(fetchImpl, remoteId, { title }));
    },
    async archive(remoteId) {
      await ok(await patch(fetchImpl, remoteId, { archived: true }));
    },
    async unarchive(remoteId) {
      await ok(await patch(fetchImpl, remoteId, { archived: false }));
    },
    async delete(remoteId) {
      await ok(await fetchImpl(conversationUrl(remoteId), { method: "DELETE" }));
    },
    async fetch(threadId) {
      const { threads } = await list();
      const found = threads.find((thread) => thread.remoteId === threadId);
      if (!found) throw new Error("no such conversation");
      return found;
    },
    async generateTitle(remoteId, messages) {
      const title = titleFrom(messages);
      if (title) await ok(await patch(fetchImpl, remoteId, { title }));
      return createAssistantStream((controller) => {
        if (title) controller.appendText(title);
      });
    },
  };
}

/** One conversation's stored messages as the AI SDK runtime loads them. */
export function shopperHistory(
  remoteId: () => string | undefined,
  fetchImpl: Fetch = (...args) => fetch(...args),
): ThreadHistoryAdapter {
  const loadMessages = async (): Promise<UIMessage[]> => {
    const id = remoteId();
    if (!id) return [];
    const response = await fetchImpl(conversationUrl(id, "/messages"));
    if (response.status === 404) return [];
    return (await json<{ messages: UIMessage[] }>(response)).messages;
  };
  return {
    async load() {
      return { messages: [] };
    },
    async append() {},
    withFormat<TMessage>() {
      return {
        async load() {
          const messages = await loadMessages();
          return {
            messages: messages.map((message, index) => ({
              parentId: index === 0 ? null : messages[index - 1]!.id,
              message: message as TMessage,
            })),
          };
        },
        // the API stored the turn when it answered it
        async append() {},
      };
    },
  };
}

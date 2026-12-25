import type { ThreadMessage } from "@assistant-ui/react";
import { describe, expect, it, vi } from "vitest";
import {
  shopperConversationList,
  normalizeTitle,
  shouldRefocusPencil,
  shopperHistory,
  titleFrom,
  toMetadata,
} from "@/lib/conversations";

const CONVERSATION = {
  id: "t1",
  title: null,
  status: "regular" as const,
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-02T10:00:00Z",
};

const user = (text: string) =>
  ({ role: "user", content: [{ type: "text", text }] }) as unknown as ThreadMessage;

describe("conversations", () => {
  it("maps the API's conversation to assistant-ui metadata", () => {
    expect(toMetadata(CONVERSATION)).toEqual({
      remoteId: "t1",
      status: "regular",
      title: undefined,
      lastMessageAt: new Date("2026-12-02T10:00:00Z"),
    });
    expect(toMetadata({ ...CONVERSATION, title: "Sizes", status: "archived" })).toMatchObject({
      title: "Sizes",
      status: "archived",
    });
  });

  it("lists through /api/conversations and opens a conversation the API names", async () => {
    const fetchImpl = vi.fn(async (url: string | URL | Request, init?: RequestInit) =>
      init?.method === "POST"
        ? Response.json({ ...CONVERSATION, id: "new1" }, { status: 201 })
        : Response.json({ conversations: [CONVERSATION] }),
    ) as unknown as typeof fetch;
    const adapter = shopperConversationList(fetchImpl);
    expect((await adapter.list()).threads.map((t) => t.remoteId)).toEqual(["t1"]);
    expect(await adapter.initialize("__LOCALID_x")).toEqual({
      remoteId: "new1",
      externalId: undefined,
    });
  });

  it("titles a conversation from the user's first words", () => {
    expect(titleFrom([user("  size M,\n budget under 80 ")])).toBe("size M, budget under 80");
    expect(titleFrom([user("x".repeat(100))])!.length).toBeLessThanOrEqual(60);
    expect(titleFrom([])).toBeUndefined();
  });

  it("loads a conversation's messages as a linear history", async () => {
    const messages = [
      { id: "m1", role: "user", parts: [{ type: "text", text: "hi" }] },
      { id: "m2", role: "assistant", parts: [{ type: "data-profile", data: { summary: "" } }] },
    ];
    const fetchImpl = vi.fn(async () => Response.json({ messages })) as unknown as typeof fetch;
    const history = shopperHistory(() => "t1", fetchImpl).withFormat!({
      format: "ai-sdk/v6",
      encode: () => ({}),
      decode: () => ({ parentId: null, message: {} }),
      getId: () => "",
    });
    expect(await history.load()).toEqual({
      messages: [
        { parentId: null, message: messages[0] },
        { parentId: "m1", message: messages[1] },
      ],
    });
    expect(fetchImpl).toHaveBeenCalledWith("/api/conversations/t1/messages");
  });

  it("loads nothing for a conversation not yet opened", async () => {
    const fetchImpl = vi.fn() as unknown as typeof fetch;
    const history = shopperHistory(() => undefined, fetchImpl).withFormat!({
      format: "ai-sdk/v6",
      encode: () => ({}),
      decode: () => ({ parentId: null, message: {} }),
      getId: () => "",
    });
    expect(await history.load()).toEqual({ messages: [] });
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});

describe("normalizeTitle", () => {
  it("collapses extra spaces and newlines and trims", () => {
    expect(normalizeTitle("  red   jacket \n for  winter ", "old")).toBe("red jacket for winter");
  });
  it("clips to 60 characters without an ellipsis", () => {
    expect(normalizeTitle("a".repeat(100), "old")).toBe("a".repeat(60));
  });
  it("returns null for empty or whitespace-only input", () => {
    expect(normalizeTitle("", "old")).toBeNull();
    expect(normalizeTitle("  \n\t ", "old")).toBeNull();
  });
  it("returns null when unchanged, ignoring spacing", () => {
    expect(normalizeTitle("old", "old")).toBeNull();
    expect(normalizeTitle("  old  ", "old")).toBeNull();
  });
});

describe("normalizeTitle clipping edge cases", () => {
  it("trims a space left at the clip point", () => {
    expect(normalizeTitle(`${"a".repeat(59)} bbb`, "old")).toBe("a".repeat(59));
  });
  it("returns null when the clipped result equals the current title", () => {
    expect(normalizeTitle("a".repeat(100), "a".repeat(60))).toBeNull();
  });
});

describe("shouldRefocusPencil", () => {
  it("always refocuses after Enter or Escape", () => {
    expect(shouldRefocusPencil("enter", false)).toBe(true);
    expect(shouldRefocusPencil("escape", false)).toBe(true);
  });
  it("after blur only refocuses when nothing took focus", () => {
    expect(shouldRefocusPencil("blur", true)).toBe(true);
    expect(shouldRefocusPencil("blur", false)).toBe(false);
  });
});

import type { ThreadMessage } from "@assistant-ui/react";
import { describe, expect, it, vi } from "vitest";
import { shopperHistory, shopperThreadList, titleFrom, toMetadata } from "@/lib/threads";

const THREAD = {
  id: "t1",
  title: null,
  status: "regular" as const,
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-02T10:00:00Z",
};

const user = (text: string) =>
  ({ role: "user", content: [{ type: "text", text }] }) as unknown as ThreadMessage;

describe("threads", () => {
  it("maps the API's thread to assistant-ui metadata", () => {
    expect(toMetadata(THREAD)).toEqual({
      remoteId: "t1",
      status: "regular",
      title: undefined,
      lastMessageAt: new Date("2026-12-02T10:00:00Z"),
    });
    expect(toMetadata({ ...THREAD, title: "Sizes", status: "archived" })).toMatchObject({
      title: "Sizes",
      status: "archived",
    });
  });

  it("lists through /api/threads and opens a thread the API names", async () => {
    const fetchImpl = vi.fn(async (url: string | URL | Request, init?: RequestInit) =>
      init?.method === "POST"
        ? Response.json({ ...THREAD, id: "new1" }, { status: 201 })
        : Response.json({ threads: [THREAD] }),
    ) as unknown as typeof fetch;
    const adapter = shopperThreadList(fetchImpl);
    expect((await adapter.list()).threads.map((t) => t.remoteId)).toEqual(["t1"]);
    expect(await adapter.initialize("__LOCALID_x")).toEqual({ remoteId: "new1", externalId: undefined });
  });

  it("titles a thread from the user's first words", () => {
    expect(titleFrom([user("  size M,\n budget under 80 ")])).toBe("size M, budget under 80");
    expect(titleFrom([user("x".repeat(100))])!.length).toBeLessThanOrEqual(60);
    expect(titleFrom([])).toBeUndefined();
  });

  it("loads a thread's messages as a linear history", async () => {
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
    expect(fetchImpl).toHaveBeenCalledWith("/api/threads/t1/messages");
  });

  it("loads nothing for a thread not yet opened", async () => {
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

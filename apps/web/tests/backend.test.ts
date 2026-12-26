import { describe, expect, it, vi } from "vitest";
import { forward, type Session } from "@/lib/backend";

const API = "http://api.test";
const signedIn: Session = { userId: "user_1", getToken: async () => "session-token" };

function recorder(response: () => Response = () => Response.json({ ok: true })) {
  const calls: { url: string; init: RequestInit }[] = [];
  const fetchImpl = vi.fn(async (url: string | URL | Request, init?: RequestInit) => {
    calls.push({ url: String(url), init: init ?? {} });
    return response();
  }) as unknown as typeof fetch;
  return { calls, fetchImpl };
}

const sent = (init: RequestInit) => new Headers(init.headers);

describe("forward", () => {
  it("answers 401 without a session and never calls the API", async () => {
    const { calls, fetchImpl } = recorder();
    const response = await forward(new Request("http://web.test/api/conversations"), {
      session: { userId: null, getToken: async () => null },
      apiUrl: API,
      path: "/v1/conversations",
      fetchImpl,
    });
    expect(response.status).toBe(401);
    expect(response.headers.get("www-authenticate")).toBe("Bearer");
    expect(calls).toHaveLength(0);
  });

  it("answers 401 when the session has no token", async () => {
    const { calls, fetchImpl } = recorder();
    const response = await forward(new Request("http://web.test/api/conversations"), {
      session: { userId: "user_1", getToken: async () => null },
      apiUrl: API,
      path: "/v1/conversations",
      fetchImpl,
    });
    expect(response.status).toBe(401);
    expect(calls).toHaveLength(0);
  });

  it("sends the Clerk session token as the bearer, and the body as it came", async () => {
    const { calls, fetchImpl } = recorder();
    const body = JSON.stringify({ id: "chat1", messages: [] });
    await forward(
      new Request("http://web.test/api/chat", {
        method: "POST",
        body,
        headers: { "content-type": "application/json", cookie: "__session=secret" },
      }),
      { session: signedIn, apiUrl: API, path: "/v1/chat", fetchImpl },
    );
    expect(calls).toHaveLength(1);
    const call = calls[0]!;
    expect(call.url).toBe("http://api.test/v1/chat");
    expect(call.init.method).toBe("POST");
    expect(call.init.body).toBe(body);
    const headers = sent(call.init);
    expect(headers.get("authorization")).toBe("Bearer session-token");
    expect(headers.get("content-type")).toBe("application/json");
    // the browser's cookies stay here
    expect(headers.get("cookie")).toBeNull();
  });

  it("passes the Vercel OIDC token through when the request has one", async () => {
    const { calls, fetchImpl } = recorder();
    await forward(
      new Request("http://web.test/api/conversations", {
        headers: { "x-vercel-oidc-token": "oidc-1" },
      }),
      { session: signedIn, apiUrl: API, path: "/v1/conversations", fetchImpl },
    );
    expect(sent(calls[0]!.init).get("x-vercel-oidc-token")).toBe("oidc-1");
  });

  it("sends no OIDC header when the request has none", async () => {
    const { calls, fetchImpl } = recorder();
    await forward(new Request("http://web.test/api/conversations"), {
      session: signedIn,
      apiUrl: API,
      path: "/v1/conversations",
      fetchImpl,
    });
    expect(sent(calls[0]!.init).has("x-vercel-oidc-token")).toBe(false);
    expect(calls[0]!.init.body).toBeUndefined();
  });

  it("keeps a well-formed correlation id from the request", async () => {
    const { calls, fetchImpl } = recorder();
    await forward(
      new Request("http://web.test/api/conversations", {
        headers: { "x-correlation-id": "web-1.a_b" },
      }),
      { session: signedIn, apiUrl: API, path: "/v1/conversations", fetchImpl },
    );
    expect(sent(calls[0]!.init).get("x-correlation-id")).toBe("web-1.a_b");
  });

  it.each([undefined, "", "has space", "a".repeat(129)])(
    "makes a correlation id when the request has no usable one (%s)",
    async (incoming) => {
      const { calls, fetchImpl } = recorder();
      const headers: Record<string, string> =
        incoming === undefined ? {} : { "x-correlation-id": incoming };
      await forward(new Request("http://web.test/api/conversations", { headers }), {
        session: signedIn,
        apiUrl: API,
        path: "/v1/conversations",
        fetchImpl,
      });
      expect(sent(calls[0]!.init).get("x-correlation-id")).toMatch(/^[0-9a-f-]{36}$/);
    },
  );

  it("passes the API's correlation id back", async () => {
    const { fetchImpl } = recorder(() =>
      Response.json({ ok: true }, { headers: { "x-correlation-id": "c-1" } }),
    );
    const response = await forward(new Request("http://web.test/api/conversations"), {
      session: signedIn,
      apiUrl: API,
      path: "/v1/conversations",
      fetchImpl,
    });
    expect(response.headers.get("x-correlation-id")).toBe("c-1");
  });

  it("streams the chat response back with the UI message stream headers", async () => {
    const events = ['data: {"type":"start","messageId":"m1"}\n\n', "data: [DONE]\n\n"];
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const event of events) controller.enqueue(new TextEncoder().encode(event));
        controller.close();
      },
    });
    const { fetchImpl } = recorder(
      () =>
        new Response(stream, {
          headers: {
            "content-type": "text/event-stream",
            "x-vercel-ai-ui-message-stream": "v1",
            "cache-control": "no-cache",
            "x-accel-buffering": "no",
            "set-cookie": "upstream=1",
          },
        }),
    );
    const response = await forward(
      new Request("http://web.test/api/chat", { method: "POST", body: "{}" }),
      {
        session: signedIn,
        apiUrl: API,
        path: "/v1/chat",
        fetchImpl,
      },
    );
    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toBe("text/event-stream");
    expect(response.headers.get("x-vercel-ai-ui-message-stream")).toBe("v1");
    expect(response.headers.get("cache-control")).toBe("no-cache");
    expect(response.headers.get("x-accel-buffering")).toBe("no");
    expect(response.headers.get("set-cookie")).toBeNull();
    expect(response.body).toBeInstanceOf(ReadableStream);
    expect(await response.text()).toBe(events.join(""));
  });

  it("keeps the API's status and problem body", async () => {
    const { fetchImpl } = recorder(
      () =>
        new Response(JSON.stringify({ title: "Not Found", status: 404 }), {
          status: 404,
          headers: { "content-type": "application/problem+json" },
        }),
    );
    const response = await forward(new Request("http://web.test/api/conversations/x/messages"), {
      session: signedIn,
      apiUrl: API,
      path: "/v1/conversations/x/messages",
      fetchImpl,
    });
    expect(response.status).toBe(404);
    expect(response.headers.get("content-type")).toBe("application/problem+json");
    expect(await response.json()).toEqual({ title: "Not Found", status: 404 });
  });

  it("answers a delete's 204 with no body", async () => {
    const { calls, fetchImpl } = recorder(() => new Response(null, { status: 204 }));
    const response = await forward(
      new Request("http://web.test/api/conversations/t1", { method: "DELETE" }),
      {
        session: signedIn,
        apiUrl: API,
        path: "/v1/conversations/t1",
        fetchImpl,
      },
    );
    expect(response.status).toBe(204);
    expect(response.body).toBeNull();
    expect(calls[0]!.init.method).toBe("DELETE");
  });

  it("passes back the API's order not to sniff a picture", async () => {
    const { fetchImpl } = recorder(
      () => new Response("webp", { headers: { "x-content-type-options": "nosniff" } }),
    );
    const response = await forward(new Request("http://web.test/api/closet"), {
      session: signedIn,
      apiUrl: API,
      path: "/v1/closet",
      fetchImpl,
    });
    expect(response.headers.get("x-content-type-options")).toBe("nosniff");
  });

  it("answers 502 when the API cannot be reached", async () => {
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("fetch failed");
    }) as unknown as typeof fetch;
    const response = await forward(new Request("http://web.test/api/conversations"), {
      session: signedIn,
      apiUrl: API,
      path: "/v1/conversations",
      fetchImpl,
    });
    expect(response.status).toBe(502);
  });
});

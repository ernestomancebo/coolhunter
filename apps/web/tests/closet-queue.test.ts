import { createHmac } from "node:crypto";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { READ_TOPIC, readMessage, retryReading } from "@/lib/closet-queue";

const ID = "0f8fad5b-d9cb-469f-a165-70867728950e";
const OTHER = "7c9e6679-7425-40de-944b-e07fc1f90ae7";

// the wire format: a key derived from the read secret, then the id under it
const sign = (id: string, secret = "read-secret") =>
  createHmac("sha256", createHmac("sha256", secret).update("closet-read-msg").digest())
    .update(id)
    .digest("hex");
const signed = (garmentId = ID) => ({ garmentId, sig: sign(garmentId) });

const queue = vi.hoisted(() => ({
  send: vi.fn(),
  handleCallback: vi.fn(),
  later: [] as (() => Promise<void>)[],
}));
vi.mock("@vercel/queue", () => ({ send: queue.send, handleCallback: queue.handleCallback }));
vi.mock("next/server", () => ({
  after: (task: () => Promise<void>) => void queue.later.push(task),
}));
vi.mock("@/lib/session", () => ({
  clerkSession: async () => ({ userId: "u1", getToken: async () => "tok" }),
}));

beforeEach(() => {
  queue.send.mockReset().mockResolvedValue({ messageId: "m1" });
  queue.handleCallback.mockReset().mockReturnValue(async () => Response.json({}));
  queue.later.length = 0;
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

const outcome = (value: unknown, status = 200) =>
  vi.fn<(url: string, init: RequestInit) => Promise<Response>>(async () =>
    Response.json(value, { status }),
  );

const read = (message: unknown, fetchImpl: typeof fetch, over = {}) =>
  readMessage(message, {
    secret: "read-secret",
    apiUrl: "http://api",
    oidc: "oidc-token",
    fetchImpl,
    ...over,
  });

describe("readMessage", () => {
  it("asks the API to read the garment, with the read secret and the OIDC token", async () => {
    const upstream = outcome({ outcome: "done" });
    await expect(
      read({ ...signed(), secret: "theirs" }, upstream as typeof fetch),
    ).resolves.toBeUndefined();
    const [url, init] = upstream.mock.calls[0] ?? [];
    expect(url).toBe("http://api/internal/closet/read");
    expect(init?.method).toBe("POST");
    expect(init?.redirect).toBe("error");
    expect(init?.body).toBe(JSON.stringify({ garment_id: ID }));
    const headers = new Headers(init?.headers);
    expect(headers.get("authorization")).toBe("Bearer read-secret");
    expect(headers.get("x-vercel-oidc-token")).toBe("oidc-token");
  });

  it.each([
    ["retry", outcome({ outcome: "retry" })],
    ["5xx", outcome({}, 503)],
    ["a refused secret", outcome({}, 401)],
    ["an unknown answer", outcome({ outcome: "later" })],
    [
      "a network error",
      vi.fn(async () => {
        throw new TypeError("fetch failed");
      }),
    ],
  ])("throws on %s", async (_name, upstream) => {
    await expect(read(signed(), upstream as typeof fetch)).rejects.toThrow();
  });

  it.each([null, "x", {}, { garmentId: 1 }, { garmentId: "../purge" }])(
    "drops the malformed message %j without a call",
    async (message) => {
      const upstream = outcome({ outcome: "done" });
      await expect(read(message, upstream as typeof fetch)).resolves.toBeUndefined();
      expect(upstream).not.toHaveBeenCalled();
    },
  );

  it.each([
    ["no signature", { garmentId: ID }],
    ["a signature that is not a string", { garmentId: ID, sig: 1 }],
    ["a short signature", { garmentId: ID, sig: "ab" }],
    ["another garment's signature", { garmentId: ID, sig: sign(OTHER) }],
    ["another secret's signature", { garmentId: ID, sig: sign(ID, "guess") }],
    ["a same-length multibyte signature", { garmentId: ID, sig: "é".repeat(64) }],
  ])("drops a message with %s without a call", async (_name, message) => {
    const upstream = outcome({ outcome: "done" });
    await expect(read(message, upstream as typeof fetch)).resolves.toBeUndefined();
    expect(upstream).not.toHaveBeenCalled();
  });

  it("throws without a secret, without a call", async () => {
    const upstream = outcome({ outcome: "done" });
    await expect(read(signed(), upstream as typeof fetch, { secret: undefined })).rejects.toThrow();
    expect(upstream).not.toHaveBeenCalled();
  });
});

describe("retryReading", () => {
  it("backs off from 15 seconds to a minute", () => {
    expect([1, 2, 3, 4, 50].map(retryReading)).toEqual([15, 30, 60, 60, 60]);
  });
});

describe("/api/closet/garments/queue", () => {
  const post = async (upstream: ReturnType<typeof outcome>) => {
    vi.stubGlobal("fetch", upstream);
    const { POST } = await import("@/app/api/closet/garments/queue/route");
    return POST(
      new Request("http://app/api/closet/garments/queue", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ ids: [ID, OTHER] }),
      }),
    );
  };

  describe("on Vercel", () => {
    beforeEach(() => {
      vi.stubEnv("VERCEL", "1");
      vi.stubEnv("CLOSET_READ_SECRET", "read-secret");
    });

    it("sends only the signed garment id, one message for each id the API returns", async () => {
      const upstream = outcome({ queued: [ID] });
      const response = await post(upstream);
      expect(response.status).toBe(200);
      expect(await response.json()).toEqual({ queued: [ID] });
      expect(upstream.mock.calls[0]?.[0]).toContain("/v1/closet/garments/queue");
      expect(queue.send.mock.calls).toEqual([[READ_TOPIC, signed()]]);
      expect(queue.later).toHaveLength(0);
    });

    it("answers success for the ids even when one send fails, and logs no id", async () => {
      const logged = [
        vi.spyOn(console, "log").mockImplementation(() => {}),
        vi.spyOn(console, "warn").mockImplementation(() => {}),
        vi.spyOn(console, "error").mockImplementation(() => {}),
      ];
      queue.send.mockRejectedValueOnce(new Error(`no queue for ${ID}`));
      const response = await post(outcome({ queued: [ID, OTHER] }));
      expect(response.status).toBe(200);
      expect(await response.json()).toEqual({ queued: [ID, OTHER] });
      expect(queue.send).toHaveBeenCalledTimes(2);
      const lines = JSON.stringify(logged.flatMap((spy) => spy.mock.calls));
      expect(lines).toContain("not sent");
      expect(lines).not.toContain(ID);
      expect(lines).not.toContain(OTHER);
    });

    it.each([{}, { queued: null }, { queued: "x" }, null])(
      "sends nothing, without failing, for the answer %j",
      async (body) => {
        const response = await post(outcome(body));
        expect(response.status).toBe(200);
        expect(await response.json()).toEqual(body);
        expect(queue.send).not.toHaveBeenCalled();
      },
    );

    it("does not fail for an answer that is not JSON", async () => {
      const response = await post(vi.fn(async () => new Response("ok")));
      expect(response.status).toBe(200);
      expect(queue.send).not.toHaveBeenCalled();
    });

    it("passes a refusal through and sends nothing", async () => {
      const response = await post(outcome({ title: "no such garment" }, 404));
      expect(response.status).toBe(404);
      expect(queue.send).not.toHaveBeenCalled();
    });
  });

  describe("locally", () => {
    beforeEach(() => {
      vi.stubEnv("VERCEL", undefined);
      vi.stubEnv("CLOSET_READ_SECRET", "read-secret");
    });

    it("reads after answering, one at a time, up to four tries each, and sends nothing", async () => {
      vi.useFakeTimers();
      const warned = vi.spyOn(console, "warn").mockImplementation(() => {});
      let running = 0;
      let most = 0;
      const reads: string[] = [];
      const upstream = vi.fn(async (url: string, init: RequestInit) => {
        if (!url.endsWith("/internal/closet/read")) return Response.json({ queued: [ID, OTHER] });
        most = Math.max(most, ++running);
        const { garment_id } = JSON.parse(init.body as string);
        reads.push(garment_id);
        await Promise.resolve();
        running--;
        return Response.json({ outcome: garment_id === ID ? "retry" : "done" });
      });
      const response = await post(upstream);
      expect(await response.json()).toEqual({ queued: [ID, OTHER] });
      expect(reads).toEqual([]);
      const done = Promise.all(queue.later.map((task) => task()));
      await vi.runAllTimersAsync();
      await done;
      expect(reads).toEqual([ID, ID, ID, ID, OTHER]);
      expect(most).toBe(1);
      expect(queue.send).not.toHaveBeenCalled();
      expect(JSON.stringify(warned.mock.calls)).not.toContain(ID);
    });
  });
});

describe("/api/queues/read-garment", () => {
  const delivery = () =>
    new Request("http://app/api/queues/read-garment", {
      method: "POST",
      headers: { "x-vercel-oidc-token": "oidc-token", authorization: "Bearer theirs" },
    });
  const route = () => import("@/app/api/queues/read-garment/route");

  it("is not found off Vercel, where the route has no trigger", async () => {
    vi.stubEnv("VERCEL", undefined);
    const { POST } = await route();
    expect((await POST(delivery())).status).toBe(404);
    expect(queue.handleCallback).not.toHaveBeenCalled();
  });

  it("hands the delivery to the queue SDK, which reads with our secret and backs off", async () => {
    vi.stubEnv("VERCEL", "1");
    vi.stubEnv("CLOSET_READ_SECRET", "read-secret");
    const upstream = outcome({ outcome: "done" });
    vi.stubGlobal("fetch", upstream);
    const { POST, maxDuration } = await route();
    const request = delivery();
    const callback = vi.fn<(request: Request) => Promise<Response>>(async () =>
      Response.json({ status: "success" }),
    );
    queue.handleCallback.mockReturnValue(callback);
    expect((await POST(request)).status).toBe(200);
    expect(callback).toHaveBeenCalledWith(request);
    expect(maxDuration).toBe(300);

    const [handler, options] = queue.handleCallback.mock.calls[0] ?? [];
    await handler(signed());
    const headers = new Headers(upstream.mock.calls[0]?.[1].headers);
    expect(headers.get("authorization")).toBe("Bearer read-secret");
    expect(headers.get("x-vercel-oidc-token")).toBe("oidc-token");
    expect(options.retry(new Error("busy"), { deliveryCount: 2 })).toEqual({ afterSeconds: 30 });
  });
});

describe("vercel.json", () => {
  const config = JSON.parse(readFileSync(path.resolve(__dirname, "../../../vercel.json"), "utf8"));
  const functions = config.services.web.functions;

  it("gives every queue route a trigger, which is what takes it off the public web", () => {
    const routes = readdirSync(path.resolve(__dirname, "../app/api/queues"), { recursive: true })
      .map(String)
      .filter((file) => file.endsWith("route.ts"))
      .map((file) => `app/api/queues/${file}`);
    expect(Object.keys(functions)).toEqual(routes);
    for (const file of routes) expect(existsSync(path.resolve(__dirname, "..", file))).toBe(true);
  });

  it("delivers the closet topic well past the four read attempts", () => {
    expect(functions["app/api/queues/read-garment/route.ts"].experimentalTriggers).toEqual([
      { type: "queue/v2beta", topic: READ_TOPIC, retryAfterSeconds: 15, maxDeliveries: 100 },
    ]);
  });
});

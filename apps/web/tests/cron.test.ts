import { describe, expect, it, vi } from "vitest";
import { purge } from "@/lib/cron";

const API = "http://api.test";

function api() {
  const fetchImpl = vi.fn(async () =>
    Response.json({ conversations: 2, files_failed: 0, selfies: 1 }),
  ) as unknown as typeof fetch & ReturnType<typeof vi.fn>;
  return fetchImpl;
}

const cron = (authorization?: string) =>
  new Request("http://web.test/api/cron/purge", {
    headers: authorization ? { authorization } : {},
  });

describe("cron purge", () => {
  it("is not found when no CRON_SECRET is set", async () => {
    const fetchImpl = api();
    const response = await purge(cron("Bearer "), { secret: undefined, apiUrl: API, fetchImpl });
    expect(response.status).toBe(404);
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it.each([undefined, "Bearer wrong", "bearer s3cret", "s3cret", "Bearer s3cret2"])(
    "refuses authorization %s",
    async (authorization) => {
      const fetchImpl = api();
      const response = await purge(cron(authorization), {
        secret: "s3cret",
        apiUrl: API,
        fetchImpl,
      });
      expect(response.status).toBe(401);
      expect(fetchImpl).not.toHaveBeenCalled();
    },
  );

  it("posts the purge with the same bearer and returns its JSON", async () => {
    const fetchImpl = api();
    const response = await purge(cron("Bearer s3cret"), {
      secret: "s3cret",
      apiUrl: API,
      fetchImpl,
    });
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ conversations: 2, files_failed: 0, selfies: 1 });
    const [url, init] = fetchImpl.mock.calls[0]! as [string, RequestInit];
    expect(url).toBe("http://api.test/internal/purge");
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("authorization")).toBe("Bearer s3cret");
  });

  it("sends a new correlation id with the purge", async () => {
    const fetchImpl = api();
    await purge(cron("Bearer s3cret"), { secret: "s3cret", apiUrl: API, fetchImpl });
    const [, init] = fetchImpl.mock.calls[0]! as [string, RequestInit];
    expect(new Headers(init.headers).get("x-correlation-id")).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/,
    );
  });

  it("reuses a well-formed incoming correlation id", async () => {
    const fetchImpl = api();
    const request = new Request("http://web.test/api/cron/purge", {
      headers: { authorization: "Bearer s3cret", "x-correlation-id": "abc-123" },
    });
    await purge(request, { secret: "s3cret", apiUrl: API, fetchImpl });
    const [, init] = fetchImpl.mock.calls[0]! as [string, RequestInit];
    expect(new Headers(init.headers).get("x-correlation-id")).toBe("abc-123");
  });
});

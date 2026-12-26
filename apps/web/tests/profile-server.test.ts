import { describe, expect, it, vi } from "vitest";
import { fetchProfile } from "@/lib/profile-server";
import { profile } from "./profile-fixture";

const session = { userId: "user_1", getToken: async () => "tok" };
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

describe("fetchProfile", () => {
  it("reads the profile with the Clerk token", async () => {
    const fetchImpl = vi.fn(async () => json(profile()));
    const result = await fetchProfile({ session, apiUrl: "http://api", fetchImpl });
    expect(result?.onboarding.needed).toBe(true);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://api/v1/profile");
    expect((init.headers as Headers).get("authorization")).toBe("Bearer tok");
  });

  it("gives the request a timeout signal and returns null when it hangs", async () => {
    let seen: AbortSignal | undefined;
    const fetchImpl = (_url: unknown, init?: RequestInit) =>
      new Promise<Response>((_resolve, reject) => {
        seen = init?.signal ?? undefined;
        const abort = () => reject(new Error("aborted"));
        if (seen?.aborted) abort();
        else seen?.addEventListener("abort", abort);
      });
    // the token may arrive after the timeout: a signal already aborted must count too
    const slow = {
      userId: "user_1",
      getToken: () => new Promise<string>((resolve) => setTimeout(() => resolve("tok"), 40)),
    };
    const result = await fetchProfile({
      session: slow,
      apiUrl: "http://api",
      fetchImpl: fetchImpl as typeof fetch,
      timeoutMs: 20,
    });
    expect(seen).toBeDefined();
    expect(result).toBeNull();
  });

  it("returns null on an API error, an unreadable body, a network failure or no session", async () => {
    expect(
      await fetchProfile({ session, apiUrl: "http://api", fetchImpl: async () => json({}, 500) }),
    ).toBeNull();
    expect(
      await fetchProfile({
        session,
        apiUrl: "http://api",
        fetchImpl: async () => json({ nope: 1 }),
      }),
    ).toBeNull();
    expect(
      await fetchProfile({
        session,
        apiUrl: "http://api",
        fetchImpl: async () => {
          throw new Error("down");
        },
      }),
    ).toBeNull();
    expect(
      await fetchProfile({
        session: { userId: null, getToken: async () => null },
        apiUrl: "http://api",
      }),
    ).toBeNull();
  });
});

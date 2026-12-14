import { afterEach, describe, expect, it, vi } from "vitest";
import { isApiPath, isPublicPath } from "@/lib/routes";
import { conversationPath } from "@/lib/api-route";

vi.mock("@/lib/session", () => ({
  clerkSession: async () => ({ userId: "u1", getToken: async () => "tok" }),
}));

describe("routes", () => {
  it.each(["/sign-in", "/sign-in/factor-one", "/sign-up", "/waitlist", "/api/cron/purge", "/.well-known/ucp/profile.json"])(
    "%s is public",
    (path) => expect(isPublicPath(path)).toBe(true),
  );

  it.each(["/", "/api/chat", "/api/conversations", "/api/selfie", "/api/products", "/api/cron", "/sign-inx", "/waitlisted", "/.well-known", "/well-known/x"])(
    "%s needs a session",
    (path) => expect(isPublicPath(path)).toBe(false),
  );

  it("knows API paths", () => {
    expect(isApiPath("/api/chat")).toBe(true);
    expect(isApiPath("/apis")).toBe(false);
  });

  it("builds conversation paths only from usable ids", () => {
    expect(conversationPath("abc_1-2", "/messages")).toBe("/v1/conversations/abc_1-2/messages");
    expect(conversationPath("../internal/purge")).toBeNull();
    expect(conversationPath("a/b")).toBeNull();
  });

  describe("/api/products", () => {
    afterEach(() => vi.unstubAllGlobals());

    it("forwards to /v1/products with the query string intact", async () => {
      const upstream = vi.fn(async () => Response.json({ products: [] }));
      vi.stubGlobal("fetch", upstream);
      const { GET } = await import("@/app/api/products/route");
      const response = await GET(new Request("http://app/api/products?ids=p1%3Av1%2Cp2&country=ES"));
      expect(response.status).toBe(200);
      const [url, init] = upstream.mock.calls[0] as unknown as [string, RequestInit];
      expect(url.endsWith("/v1/products?ids=p1%3Av1%2Cp2&country=ES")).toBe(true);
      expect(init.method).toBe("GET");
    });
  });
});

import { afterEach, describe, expect, it, vi } from "vitest";
import { conversationPath } from "@/lib/api-route";
import { isApiPath, isPublicPath } from "@/lib/routes";

vi.mock("@/lib/session", () => ({
  clerkSession: async () => ({ userId: "u1", getToken: async () => "tok" }),
}));

describe("routes", () => {
  it.each([
    "/",
    "/privacy",
    "/.well-known/ucp/profile.json",
    "/sign-in",
    "/sign-in/factor-one",
    "/sign-up",
    "/waitlist",
    "/api/cron/purge",
  ])("%s is public", (path) => expect(isPublicPath(path)).toBe(true));

  it.each([
    "/chat",
    "/privacy/x",
    "/.well-known",
    "/api/chat",
    "/api/conversations",
    "/api/selfie",
    "/api/products",
    "/api/cron",
    "/profile/style-quiz",
    "/api/profile/style-quiz",
    "/sign-inx",
    "/waitlisted",
    "/well-known/x",
  ])("%s needs a session", (path) => expect(isPublicPath(path)).toBe(false));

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

    const call = async (query: string, status = 200) => {
      const upstream = vi.fn(async () => Response.json({ products: [] }, { status }));
      vi.stubGlobal("fetch", upstream);
      const { GET } = await import("@/app/api/products/route");
      const response = await GET(new Request(`http://app/api/products${query}`));
      const [url, init] = upstream.mock.calls[0] as unknown as [string, RequestInit];
      return { response, url, init };
    };

    it("forwards to /v1/products with ids and country intact", async () => {
      const { response, url, init } = await call("?ids=p1%3Av1%2Cp2&country=ES");
      expect(response.status).toBe(200);
      expect(url.endsWith("/v1/products?ids=p1%3Av1%2Cp2&country=ES")).toBe(true);
      expect(init.method).toBe("GET");
    });

    it("drops any other parameter", async () => {
      const { url } = await call("?ids=p1&country=US&debug=1");
      expect(url.endsWith("/v1/products?ids=p1&country=US")).toBe(true);
      expect(url).not.toContain("debug");
    });

    it.each([503, 404])("passes %s through", async (status) => {
      const { response } = await call("?ids=p1&country=US", status);
      expect(response.status).toBe(status);
    });
  });
});

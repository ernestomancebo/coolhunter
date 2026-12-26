import { afterEach, describe, expect, it, vi } from "vitest";
import { conversationPath, searchPagesPath } from "@/lib/api-route";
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
    "/api/queues/read-garment",
  ])("%s is public", (path) => expect(isPublicPath(path)).toBe(true));

  it.each([
    "/chat",
    "/privacy/x",
    "/.well-known",
    "/api/chat",
    "/api/conversations",
    "/api/selfie",
    "/api/products",
    "/api/fragrances",
    "/api/cron",
    "/api/queues",
    "/api/closet/garments/queue",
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

  it("builds search page paths only from usable ids, each segment encoded", () => {
    expect(searchPagesPath("chat-1", "0f0f")).toBe("/v1/conversations/chat-1/searches/0f0f/pages");
    expect(searchPagesPath("chat-1", "msg_1-2")).toBe(
      "/v1/conversations/chat-1/searches/msg_1-2/pages",
    );
    const unusable: [string, string][] = [
      ["../internal", "s1"],
      ["chat-1", "../../purge"],
      ["chat-1", "a/b"],
      ["chat-1", "a.b"],
      ["chat-1", "msg_1.2"],
      ["chat-1", ""],
      ["chat-1", "x".repeat(201)],
    ];
    for (const [id, searchId] of unusable) {
      expect(searchPagesPath(id, searchId)).toBeNull();
    }
  });

  describe("/api/conversations/[id]/searches/[searchId]/pages", () => {
    afterEach(() => vi.unstubAllGlobals());

    const call = async (id: string, searchId: string, body: unknown, status = 200) => {
      const upstream = vi.fn(async () =>
        Response.json({ items: [], matches: [], next_cursor: null }, { status }),
      );
      vi.stubGlobal("fetch", upstream);
      const { POST } = await import("@/app/api/conversations/[id]/searches/[searchId]/pages/route");
      const response = await POST(
        new Request("http://app/api/x", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify(body),
        }),
        { params: Promise.resolve({ id, searchId }) },
      );
      return { response, upstream };
    };

    it("forwards the cursor to the conversation's search", async () => {
      const { response, upstream } = await call("chat-1", "0f0f", { cursor: "c2" });
      expect(response.status).toBe(200);
      const [url, init] = upstream.mock.calls[0] as unknown as [string, RequestInit];
      expect(url.endsWith("/v1/conversations/chat-1/searches/0f0f/pages")).toBe(true);
      expect(init.method).toBe("POST");
      expect(init.headers instanceof Headers && init.headers.get("authorization")).toBe(
        "Bearer tok",
      );
    });

    it("answers 404 for an unusable id without calling the API", async () => {
      const { response, upstream } = await call("chat-1", "../../internal/purge", {
        cursor: "c2",
      });
      expect(response.status).toBe(404);
      expect(upstream).not.toHaveBeenCalled();
    });

    it.each([409, 503, 404, 422])("passes %s through", async (status) => {
      const { response } = await call("chat-1", "0f0f", { cursor: "c2" }, status);
      expect(response.status).toBe(status);
    });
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

  describe("/api/fragrances", () => {
    afterEach(() => vi.unstubAllGlobals());

    const call = async (query: string, status = 200) => {
      const upstream = vi.fn(async () => Response.json({ fragrances: [] }, { status }));
      vi.stubGlobal("fetch", upstream);
      const { GET } = await import("@/app/api/fragrances/route");
      const response = await GET(new Request(`http://app/api/fragrances${query}`));
      const [url, init] = upstream.mock.calls[0] as unknown as [string, RequestInit];
      return { response, url, init };
    };

    it("forwards to /v1/fragrances with the ids intact", async () => {
      const { response, url, init } = await call("?ids=a1%2Cb_2");
      expect(response.status).toBe(200);
      expect(url.endsWith("/v1/fragrances?ids=a1%2Cb_2")).toBe(true);
      expect(init.method).toBe("GET");
    });

    it("forwards only ids", async () => {
      const { url } = await call("?ids=a1&country=US&debug=1");
      expect(url.endsWith("/v1/fragrances?ids=a1")).toBe(true);
      expect(url).not.toContain("debug");
      expect(url).not.toContain("country");
    });

    it.each([503, 404])("passes %s through", async (status) => {
      const { response } = await call("?ids=a1", status);
      expect(response.status).toBe(status);
    });
  });
});

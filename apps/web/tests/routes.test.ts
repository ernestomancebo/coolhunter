import { describe, expect, it } from "vitest";
import { isApiPath, isPublicPath } from "@/lib/routes";
import { conversationPath } from "@/lib/api-route";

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
  ])(
    "%s is public",
    (path) => expect(isPublicPath(path)).toBe(true),
  );

  it.each(["/chat", "/privacy/x", "/.well-known", "/api/chat", "/api/conversations", "/api/selfie", "/api/cron", "/sign-inx", "/waitlisted"])(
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
});

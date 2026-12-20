import { beforeEach, describe, expect, it, vi } from "vitest";
import { isPublicPath } from "@/lib/routes";
import { profilePath } from "@/lib/api-route";

const toShopper = vi.fn<(request: Request, path: string) => Promise<Response>>(
  async () => new Response("ok"),
);
vi.mock("@/lib/api-route", async (original) => ({
  ...(await original<typeof import("@/lib/api-route")>()),
  toShopper: (request: Request, path: string) => toShopper(request, path),
}));

describe("profile proxy", () => {
  beforeEach(() => toShopper.mockClear());

  it("test_profile_path_adds_the_v1_prefix", () => {
    expect(profilePath()).toBe("/v1/profile");
    expect(profilePath("/colour-study/confirm")).toBe("/v1/profile/colour-study/confirm");
  });

  it("needs a session", () => {
    expect(isPublicPath("/api/profile")).toBe(false);
    expect(isPublicPath("/api/profile/colour-study/selfie")).toBe(false);
    expect(isPublicPath("/api/profile/style-quiz")).toBe(false);
  });

  it("test_each_route_forwards_its_method_and_path", async () => {
    const root = await import("@/app/api/profile/route");
    const study = await import("@/app/api/profile/colour-study/route");
    const selfie = await import("@/app/api/profile/colour-study/selfie/route");
    const answers = await import("@/app/api/profile/colour-study/answers/route");
    const confirm = await import("@/app/api/profile/colour-study/confirm/route");
    const quiz = await import("@/app/api/profile/style-quiz/route");
    const preview = await import("@/app/api/profile/style-quiz/preview/route");
    const cases: [(r: Request) => Promise<Response>, string, string][] = [
      [root.GET, "GET", "/v1/profile"],
      [root.PATCH, "PATCH", "/v1/profile"],
      [root.DELETE, "DELETE", "/v1/profile"],
      [study.GET, "GET", "/v1/profile/colour-study"],
      [study.POST, "POST", "/v1/profile/colour-study"],
      [study.DELETE, "DELETE", "/v1/profile/colour-study"],
      [selfie.POST, "POST", "/v1/profile/colour-study/selfie"],
      [answers.POST, "POST", "/v1/profile/colour-study/answers"],
      [confirm.POST, "POST", "/v1/profile/colour-study/confirm"],
      [quiz.GET, "GET", "/v1/profile/style-quiz"],
      [quiz.PUT, "PUT", "/v1/profile/style-quiz"],
      [quiz.DELETE, "DELETE", "/v1/profile/style-quiz"],
      [preview.POST, "POST", "/v1/profile/style-quiz/preview"],
    ];
    for (const [handler, method, path] of cases) {
      toShopper.mockClear();
      const request = new Request("http://app.test/api/x", { method });
      await handler(request);
      expect(toShopper).toHaveBeenCalledWith(request, path);
    }
  });
});

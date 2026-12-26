import { beforeEach, describe, expect, it, vi } from "vitest";
import { closetPath, garmentPath, rolePath } from "@/lib/api-route";
import { type ClosetView, closetApi, parseCloset } from "@/lib/closet";
import { ProblemError } from "@/lib/profile";
import { isPublicPath } from "@/lib/routes";

const toShopper = vi.fn<(request: Request, path: string) => Promise<Response>>(
  async () => new Response("ok"),
);
vi.mock("@/lib/api-route", async (original) => ({
  ...(await original<typeof import("@/lib/api-route")>()),
  toShopper: (request: Request, path: string) => toShopper(request, path),
}));

const ID = "0b6a3f6e-3c1d-4e8a-9f7b-2d5c1a9e8b70";

const VIEW: ClosetView = {
  garments: [
    {
      id: ID,
      reading: "ready",
      retake_reason: null,
      stuck: false,
      kind: { family: "top", type: "t_shirt" },
      look: {
        colors: [{ name: "navy", lab: [17, 3, -18], share: 1 }],
        pattern: "plain",
        details: ["logo"],
        material: "cotton",
      },
      owner: {
        still_wears: { value: true, asked_on: "2026-12-26" },
        fit: { value: "good", asked_on: "2026-12-26" },
        keep_anyway: false,
        checked: true,
      },
      has_picture: true,
      judgement: {
        verdict: "stay",
        reason: "A basic you still wear.",
        tip: { text: "Next time, try ivory.", garment_id: null },
      },
      created_at: "2026-12-26T10:00:00Z",
    },
    {
      id: ID,
      reading: "needs_retake",
      retake_reason: "too_alike",
      stuck: false,
      kind: { family: null, type: null },
      look: { colors: [], pattern: null, details: [], material: null },
      owner: { still_wears: null, fit: null, keep_anyway: false, checked: false },
      has_picture: false,
      judgement: null,
      created_at: "2026-12-26T10:00:00Z",
    },
  ],
  gaps: [{ role: "blazer", label: "Blazer", text: "You have no blazer." }],
  roles: { blazer: true, dress_or_skirt: false },
  keep_pictures: null,
};

describe("parseCloset", () => {
  it("reads the API's view", () => {
    expect(parseCloset(structuredClone(VIEW))).toEqual(VIEW);
  });

  it.each([
    ["nothing", null],
    ["a list", []],
    ["no garments", { ...VIEW, garments: undefined }],
    ["an unknown reading", { ...VIEW, garments: [{ ...VIEW.garments[0], reading: "lost" }] }],
    ["a role that is not a boolean", { ...VIEW, roles: { blazer: "yes" } }],
  ])("returns null for %s", (_, value) => {
    expect(parseCloset(value)).toBeNull();
  });
});

describe("closetApi", () => {
  const answering = (body: unknown, status = 200) =>
    vi.fn<typeof fetch>(async () =>
      status === 204 ? new Response(null, { status }) : Response.json(body, { status }),
    );
  const sent = (f: ReturnType<typeof answering>) => {
    const [path, init] = f.mock.calls[0] ?? [];
    const body = init?.body;
    return [init?.method, path, typeof body === "string" ? JSON.parse(body) : undefined];
  };
  const reservation = { id: ID, upload_path: `closet-uploads/key/${ID}` };

  it("asks each route for what it does", async () => {
    let f = answering(VIEW);
    await expect(closetApi.view(f)).resolves.toEqual(VIEW);
    expect(sent(f)).toEqual(["GET", "/api/closet", undefined]);

    f = answering({ garments: [reservation] }, 201);
    await expect(closetApi.reserve(1, f)).resolves.toEqual([reservation]);
    expect(sent(f)).toEqual(["POST", "/api/closet/garments", { count: 1 }]);

    f = answering({ queued: [ID] });
    await expect(closetApi.queue([ID], f)).resolves.toEqual([ID]);
    expect(sent(f)).toEqual(["POST", "/api/closet/garments/queue", { ids: [ID] }]);

    f = answering(reservation, 201);
    await expect(closetApi.retake(ID, true, f)).resolves.toEqual(reservation);
    expect(sent(f)).toEqual(["POST", `/api/closet/garments/${ID}/retake`, { is_print: true }]);

    f = answering(VIEW);
    await closetApi.answer({ fit: { [ID]: "good" }, checked: [ID] }, f);
    expect(sent(f)).toEqual([
      "POST",
      "/api/closet/answers",
      { fit: { [ID]: "good" }, checked: [ID] },
    ]);

    f = answering(VIEW);
    await closetApi.change(ID, { keep_anyway: true }, f);
    expect(sent(f)).toEqual(["PATCH", `/api/closet/garments/${ID}`, { keep_anyway: true }]);

    f = answering(null, 204);
    await closetApi.remove(ID, f);
    expect(sent(f)).toEqual(["DELETE", `/api/closet/garments/${ID}`, undefined]);

    f = answering(VIEW);
    await closetApi.keepPictures(false, f);
    expect(sent(f)).toEqual(["PUT", "/api/closet/pictures", { keep: false, wording: 1 }]);

    f = answering(VIEW);
    await closetApi.showRole("blazer", false, f);
    expect(sent(f)).toEqual(["PUT", "/api/closet/roles/blazer", { shown: false }]);
  });

  it("fails on a problem and on a view it cannot read", async () => {
    await expect(
      closetApi.view(answering({ type: "garment-not-found" }, 404)),
    ).rejects.toBeInstanceOf(ProblemError);
    await expect(closetApi.view(answering({}))).rejects.toThrow("Unexpected closet");
  });
});

describe("closet proxies", () => {
  beforeEach(() => toShopper.mockClear());

  it("builds API paths, and none for an unusable id or role", () => {
    expect(closetPath()).toBe("/v1/closet");
    expect(garmentPath(ID, "/retake")).toBe(`/v1/closet/garments/${ID}/retake`);
    expect(rolePath("white_shirt")).toBe("/v1/closet/roles/white_shirt");
    for (const id of ["queue", ID.toUpperCase(), `${ID}/..`, "..", ""]) {
      expect(garmentPath(id)).toBeNull();
    }
    for (const role of ["..", "a/b", "a?b", ""]) expect(rolePath(role)).toBeNull();
  });

  it("needs a session", () => {
    expect(isPublicPath("/api/closet")).toBe(false);
    expect(isPublicPath("/api/closet/upload")).toBe(false);
    expect(isPublicPath(`/api/closet/garments/${ID}/picture`)).toBe(false);
  });

  type Handler = (request: Request, context: never) => Promise<Response>;
  const routes = async () => {
    const root = await import("@/app/api/closet/route");
    const status = await import("@/app/api/closet/status/route");
    const garments = await import("@/app/api/closet/garments/route");
    const garment = await import("@/app/api/closet/garments/[id]/route");
    const retake = await import("@/app/api/closet/garments/[id]/retake/route");
    const picture = await import("@/app/api/closet/garments/[id]/picture/route");
    const answers = await import("@/app/api/closet/answers/route");
    const pictures = await import("@/app/api/closet/pictures/route");
    const role = await import("@/app/api/closet/roles/[role]/route");
    const cases: [Handler, string, string, object?][] = [
      [root.GET, "GET", "/v1/closet"],
      [status.GET, "GET", "/v1/closet/status"],
      [garments.POST, "POST", "/v1/closet/garments"],
      [garment.PATCH, "PATCH", `/v1/closet/garments/${ID}`, { id: ID }],
      [garment.DELETE, "DELETE", `/v1/closet/garments/${ID}`, { id: ID }],
      [retake.POST, "POST", `/v1/closet/garments/${ID}/retake`, { id: ID }],
      [picture.GET, "GET", `/v1/closet/garments/${ID}/picture`, { id: ID }],
      [answers.POST, "POST", "/v1/closet/answers"],
      [pictures.PUT, "PUT", "/v1/closet/pictures"],
      [role.PUT, "PUT", "/v1/closet/roles/blazer", { role: "blazer" }],
    ];
    return cases;
  };
  const context = (params: object | undefined) => ({ params: Promise.resolve(params) }) as never;

  it("forwards each route's method and path", async () => {
    for (const [handler, method, path, params] of await routes()) {
      toShopper.mockClear();
      const request = new Request("http://app.test/api/x", { method });
      await handler(request, context(params));
      expect(toShopper).toHaveBeenCalledWith(request, path);
    }
  });

  it("an id that is not a uuid is 404 without a call", async () => {
    for (const [handler, method, , params] of await routes()) {
      if (!params || !("id" in params)) continue;
      const request = new Request("http://app.test/api/x", { method });
      const response = await handler(request, context({ id: "not-a-uuid" }));
      expect(response.status).toBe(404);
    }
    expect(toShopper).not.toHaveBeenCalled();
  });
});

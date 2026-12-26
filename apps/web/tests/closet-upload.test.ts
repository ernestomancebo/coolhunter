import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Session } from "@/lib/backend";
import {
  askMayUpload,
  CheckUnreachable,
  closetSignedToken,
  closetUploadErrorStatus,
  isClosetUploadPathname,
  NotAClosetPath,
} from "@/lib/closet-upload";
import { MAX_SELFIE_BYTES } from "@/lib/selfie";
import {
  NotSignedIn,
  selfieSignedToken,
  TOKEN_VALIDITY_MS,
  URL_VALIDITY_MS,
} from "@/lib/selfie-upload";

const USER = "user_2abcDEF";
const UUID = "0b6a3f6e-3c1d-4e8a-9f7b-2d5c1a9e8b70";
const PATH = `closet-uploads/k3y_-A/${UUID}`;
const TOKEN = { delegationToken: "d", clientSigningToken: "c", validUntil: 1 };
const IMAGES = ["image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"];

const mocks = vi.hoisted(() => ({
  userId: null as string | null,
  issue: vi.fn(),
  browserPayload: undefined as string | undefined,
  signed: undefined as unknown,
}));
vi.mock("@clerk/nextjs/server", () => ({
  auth: async () => ({ userId: mocks.userId, getToken: async () => "session-token" }),
}));
vi.mock("@vercel/blob", () => ({ issueSignedToken: mocks.issue }));
// stands for the SDK: it hands getSignedToken whatever the browser sent
vi.mock("@vercel/blob/client", () => ({
  handleUploadPresigned: async (options: {
    body: { payload: { pathname: string } };
    getSignedToken: (...args: unknown[]) => Promise<unknown>;
  }) => {
    mocks.signed = await options.getSignedToken(
      options.body.payload.pathname,
      mocks.browserPayload,
      true,
    );
    return { type: "blob.generate-presigned-url" };
  },
}));

describe("closet upload pathnames", () => {
  it("is closet-uploads/{key}/{uuid}", () => {
    expect(isClosetUploadPathname(PATH)).toBe(true);
  });

  it.each([
    ["a cutout", `closet/k3y/${UUID}`],
    ["a selfie", `selfies/${USER}/${UUID}`],
    ["no key", `closet-uploads//${UUID}`],
    ["a nested path", `closet-uploads/k/a/${UUID}`],
    ["a traversal", `closet-uploads/../${UUID}`],
    ["not a uuid", "closet-uploads/k/shirt.jpg"],
    ["an extension", `${PATH}.jpg`],
    ["a trailing newline", `${PATH}\n`],
  ])("refuses %s", (_, pathname) => {
    expect(isClosetUploadPathname(pathname)).toBe(false);
  });
});

describe("closetSignedToken", () => {
  const setup = (userId: string | null = USER, may = true) => {
    const issue = vi.fn(async () => TOKEN);
    const mayUpload = vi.fn(async () => may);
    const getSignedToken = closetSignedToken({
      userId: async () => userId,
      mayUpload,
      issue,
      storeId: "store_abc",
      now: () => 1_000_000,
    });
    return { issue, mayUpload, getSignedToken };
  };

  it("signs only when the API says this path may be uploaded", async () => {
    const { issue, mayUpload, getSignedToken } = setup(USER, false);
    const error = await getSignedToken(PATH).catch((e: unknown) => e);
    expect(mayUpload).toHaveBeenCalledWith(PATH);
    expect(issue).not.toHaveBeenCalled();
    expect(closetUploadErrorStatus(error)).toBe(403);
  });

  it("signs one path, put only, images, 10 MB, two minutes, no overwrite", async () => {
    const { issue, getSignedToken } = setup();
    const { token, urlOptions } = await getSignedToken(PATH);
    expect(token).toBe(TOKEN);
    expect(issue).toHaveBeenCalledWith({
      pathname: PATH,
      operations: ["put"],
      allowedContentTypes: IMAGES,
      maximumSizeInBytes: MAX_SELFIE_BYTES,
      validUntil: 1_000_000 + TOKEN_VALIDITY_MS,
      storeId: "store_abc",
    });
    expect(urlOptions).toEqual({
      allowedContentTypes: IMAGES,
      maximumSizeInBytes: MAX_SELFIE_BYTES,
      validUntil: 1_000_000 + URL_VALIDITY_MS,
      addRandomSuffix: false,
      allowOverwrite: false,
      ttlDays: 2,
    });
    expect(URL_VALIDITY_MS).toBe(2 * 60 * 1000);
  });

  it("refuses without a session before asking the API", async () => {
    const { issue, mayUpload, getSignedToken } = setup(null);
    await expect(getSignedToken(PATH)).rejects.toBeInstanceOf(NotSignedIn);
    expect(mayUpload).not.toHaveBeenCalled();
    expect(issue).not.toHaveBeenCalled();
  });

  it("the selfie route refuses closet paths and the closet route refuses selfie paths", async () => {
    const { issue, mayUpload, getSignedToken } = setup();
    await expect(getSignedToken(`selfies/${USER}/${UUID}`)).rejects.toBeInstanceOf(NotAClosetPath);
    expect(mayUpload).not.toHaveBeenCalled();
    const selfie = selfieSignedToken({ userId: async () => USER, issue, storeId: "s" });
    await expect(selfie(PATH)).rejects.toThrow("Not a selfie pathname");
    expect(issue).not.toHaveBeenCalled();
  });
});

describe("askMayUpload", () => {
  const session: Session = { userId: USER, getToken: async () => "session-token" };
  const ask = (status: number) => {
    const fetchImpl = vi.fn<typeof fetch>(async () => new Response(null, { status }));
    const request = new Request("http://app.test/api/closet/upload", {
      method: "POST",
      headers: { "x-vercel-oidc-token": "oidc" },
    });
    const answer = askMayUpload(request, PATH, { session, apiUrl: "http://api", fetchImpl });
    return { answer, fetchImpl };
  };

  it("posts the path to the check with the caller's own session token", async () => {
    const { answer, fetchImpl } = ask(204);
    await expect(answer).resolves.toBe(true);
    const [url, init] = fetchImpl.mock.calls[0] ?? [];
    expect(url).toBe("http://api/v1/closet/uploads/check");
    expect(init?.method).toBe("POST");
    expect(init?.body).toBe(JSON.stringify({ pathname: PATH }));
    const headers = new Headers(init?.headers);
    expect(headers.get("authorization")).toBe("Bearer session-token");
    expect(headers.get("x-vercel-oidc-token")).toBe("oidc");
  });

  it.each([200, 403, 404, 422, 429])("is a no on %i", async (status) => {
    await expect(ask(status).answer).resolves.toBe(false);
  });

  it("tells a lost session and a failing API apart from a no", async () => {
    await expect(ask(401).answer).rejects.toBeInstanceOf(NotSignedIn);
    await expect(ask(503).answer).rejects.toBeInstanceOf(CheckUnreachable);
    expect(closetUploadErrorStatus(new CheckUnreachable())).toBe(502);
  });
});

describe("the closet upload route", () => {
  const post = async (pathname: string) => {
    const { POST } = await import("@/app/api/closet/upload/route");
    return POST(
      new Request("http://app.test/api/closet/upload", {
        method: "POST",
        body: JSON.stringify({ type: "blob.generate-presigned-url", payload: { pathname } }),
      }),
    );
  };
  let api: ReturnType<typeof vi.fn<typeof fetch>>;

  beforeEach(() => {
    mocks.userId = USER;
    mocks.signed = undefined;
    mocks.issue.mockReset().mockResolvedValue(TOKEN);
    api = vi.fn<typeof fetch>(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", api);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("ignores options sent by the browser", async () => {
    mocks.browserPayload = JSON.stringify({
      pathname: `closet/k3y/${UUID}`,
      allowOverwrite: true,
      maximumSizeInBytes: 1e9,
    });
    expect((await post(PATH)).status).toBe(200);
    expect(mocks.issue).toHaveBeenCalledTimes(1);
    expect(mocks.issue.mock.calls[0]?.[0]).toMatchObject({
      pathname: PATH,
      operations: ["put"],
      maximumSizeInBytes: MAX_SELFIE_BYTES,
    });
    expect(mocks.signed).toMatchObject({ urlOptions: { allowOverwrite: false } });
  });

  it("answers 401, 403 and 400 without signing, and logs nothing", async () => {
    const logs = (["log", "info", "warn", "error", "debug"] as const).map((level) =>
      vi.spyOn(console, level),
    );
    api.mockResolvedValue(new Response(null, { status: 404 }));
    expect((await post(PATH)).status).toBe(403);
    mocks.userId = null;
    expect((await post(PATH)).status).toBe(401);
    const { POST } = await import("@/app/api/closet/upload/route");
    const callback = new Request("http://app.test/x", {
      method: "POST",
      body: JSON.stringify({ type: "blob.upload-completed" }),
    });
    expect((await POST(callback)).status).toBe(400);
    expect(mocks.issue).not.toHaveBeenCalled();
    for (const log of logs) expect(log).not.toHaveBeenCalled();
  });
});

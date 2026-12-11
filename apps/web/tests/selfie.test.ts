import { describe, expect, it, vi } from "vitest";
import {
  isSelfieContentType,
  isSelfiePathname,
  MAX_SELFIE_BYTES,
  selfiePathname,
} from "@/lib/selfie";
import {
  isTokenRequest,
  NotASelfiePath,
  NotSignedIn,
  selfieSignedToken,
  TOKEN_VALIDITY_MS,
  uploadErrorStatus,
  URL_VALIDITY_MS,
} from "@/lib/selfie-upload";

const USER = "user_2abcDEF";
const UUID = "0b6a3f6e-3c1d-4e8a-9f7b-2d5c1a9e8b70";
const TOKEN = { delegationToken: "d", clientSigningToken: "c", validUntil: 1 };

describe("selfie pathnames", () => {
  it("is selfies/{userId}/{uuid}", () => {
    expect(selfiePathname(USER, UUID)).toBe(`selfies/${USER}/${UUID}`);
    expect(isSelfiePathname(`selfies/${USER}/${UUID}`, USER)).toBe(true);
  });

  it.each([
    ["another user's prefix", `selfies/user_other/${UUID}`],
    ["no name", `selfies/${USER}/`],
    ["a nested path", `selfies/${USER}/a/${UUID}`],
    ["not a uuid", `selfies/${USER}/face.jpg`],
    ["a uuid with an extension", `selfies/${USER}/${UUID}.jpg`],
    ["a traversal", `selfies/${USER}/../${UUID}`],
    ["the conversations prefix", `conversations/${USER}/${UUID}`],
  ])("refuses %s", (_, pathname) => {
    expect(isSelfiePathname(pathname, USER)).toBe(false);
  });

  it("refuses an unusable user id", () => {
    expect(isSelfiePathname(`selfies/a/b/${UUID}`, "a/b")).toBe(false);
    expect(() => selfiePathname("", UUID)).toThrow();
    expect(() => selfiePathname(USER, "x")).toThrow();
  });

  it("takes JPEG, PNG, WebP and HEIC/HEIF only", () => {
    for (const type of ["image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"]) {
      expect(isSelfieContentType(type)).toBe(true);
    }
    for (const type of ["image/gif", "image/svg+xml", "application/pdf", "text/html", ""]) {
      expect(isSelfieContentType(type)).toBe(false);
    }
  });
});

describe("selfieSignedToken", () => {
  const setup = (userId: string | null = USER) => {
    const issue = vi.fn(async () => TOKEN);
    const getSignedToken = selfieSignedToken({
      userId: async () => userId,
      issue,
      storeId: "store_abc",
      now: () => 1_000_000,
    });
    return { issue, getSignedToken };
  };

  it("refuses without a session", async () => {
    const { issue, getSignedToken } = setup(null);
    await expect(getSignedToken(`selfies/${USER}/${UUID}`)).rejects.toBeInstanceOf(NotSignedIn);
    expect(issue).not.toHaveBeenCalled();
  });

  it("refuses a pathname outside the user's own prefix", async () => {
    const { issue, getSignedToken } = setup();
    await expect(getSignedToken(`selfies/user_other/${UUID}`)).rejects.toBeInstanceOf(NotASelfiePath);
    await expect(getSignedToken(`selfies/${USER}/face.png`)).rejects.toBeInstanceOf(NotASelfiePath);
    expect(issue).not.toHaveBeenCalled();
  });

  it("issues a put-only token for that one pathname: images, 10 MB, minutes", async () => {
    const { issue, getSignedToken } = setup();
    const pathname = `selfies/${USER}/${UUID}`;
    const { token, urlOptions } = await getSignedToken(pathname);
    expect(token).toBe(TOKEN);
    expect(issue).toHaveBeenCalledWith({
      pathname,
      operations: ["put"],
      allowedContentTypes: ["image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"],
      maximumSizeInBytes: MAX_SELFIE_BYTES,
      validUntil: 1_000_000 + TOKEN_VALIDITY_MS,
      storeId: "store_abc",
    });
    expect(MAX_SELFIE_BYTES).toBe(10 * 1024 * 1024);
    expect(TOKEN_VALIDITY_MS).toBeLessThanOrEqual(10 * 60 * 1000);
    expect(urlOptions).toMatchObject({
      allowedContentTypes: ["image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"],
      maximumSizeInBytes: MAX_SELFIE_BYTES,
      validUntil: 1_000_000 + URL_VALIDITY_MS,
      addRandomSuffix: false,
      allowOverwrite: false,
    });
    expect(urlOptions).not.toHaveProperty("callbackUrl");
  });

  it("signs with a read-write token when one is given (local runs, no OIDC)", async () => {
    const issue = vi.fn(async () => TOKEN);
    const getSignedToken = selfieSignedToken({
      userId: async () => USER,
      issue,
      storeId: undefined,
      readWriteToken: "vercel_blob_rw_store_secret",
      now: () => 1_000_000,
    });
    await getSignedToken(`selfies/${USER}/${UUID}`);
    expect(issue).toHaveBeenCalledWith(
      expect.objectContaining({ token: "vercel_blob_rw_store_secret" }),
    );
    expect(issue).not.toHaveBeenCalledWith(
      expect.objectContaining({ storeId: expect.anything() }),
    );
  });

  it("maps failures to statuses", () => {
    expect(uploadErrorStatus(new NotSignedIn())).toBe(401);
    expect(uploadErrorStatus(new NotASelfiePath())).toBe(403);
    expect(uploadErrorStatus(new Error("blob"))).toBe(400);
  });

  it("accepts token requests only, never upload-completed callbacks", () => {
    expect(isTokenRequest({ type: "blob.generate-presigned-url", payload: {} })).toBe(true);
    expect(isTokenRequest({ type: "blob.upload-completed", payload: {} })).toBe(false);
    expect(isTokenRequest(null)).toBe(false);
  });
});

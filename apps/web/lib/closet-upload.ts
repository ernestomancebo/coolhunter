/**
 * The server half of a closet photo upload: a presigned PUT URL for one pathname.
 *
 * As narrow as the selfie's (lib/selfie-upload.ts), with one difference: the API
 * chose the path, so before signing we ask it, as the caller, whether this path
 * may be uploaded. Nothing sent by the browser but the pathname is used.
 */
import type { IssuedSignedToken, IssueSignedTokenOptions } from "@vercel/blob";
import type { HandleUploadPresignedOptions } from "@vercel/blob/client";
import { forward, type Session } from "./backend";
import { MAX_SELFIE_BYTES, SELFIE_CONTENT_TYPES } from "./selfie";
import { NotSignedIn, TOKEN_VALIDITY_MS, URL_VALIDITY_MS } from "./selfie-upload";

const UPLOAD_PATH =
  /^closet-uploads\/[A-Za-z0-9_-]+\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/** True for exactly closet-uploads/{key}/{uuid}; whose it is, the API says. */
export function isClosetUploadPathname(pathname: string): boolean {
  return UPLOAD_PATH.test(pathname);
}

export class NotAClosetPath extends Error {
  constructor() {
    super("Not a closet upload pathname");
  }
}

export class CheckUnreachable extends Error {
  constructor() {
    super("The upload check is unreachable");
  }
}

type CheckOptions = { session: Session; apiUrl: string; fetchImpl?: typeof fetch };

/** Asks the API, as the caller, whether a link may be signed for this pathname. */
export async function askMayUpload(
  request: Request,
  pathname: string,
  options: CheckOptions,
): Promise<boolean> {
  const headers = new Headers(request.headers);
  headers.set("content-type", "application/json");
  headers.set("accept", "application/json");
  const check = new Request(request.url, {
    method: "POST",
    headers,
    body: JSON.stringify({ pathname }),
  });
  const { status } = await forward(check, { ...options, path: "/v1/closet/uploads/check" });
  if (status === 401) throw new NotSignedIn();
  if (status >= 500) throw new CheckUnreachable();
  return status === 204;
}

type SignedToken = Awaited<ReturnType<HandleUploadPresignedOptions["getSignedToken"]>>;

export type ClosetTokenDeps = {
  userId: () => Promise<string | null>;
  mayUpload: (pathname: string) => Promise<boolean>;
  issue: (options: IssueSignedTokenOptions) => Promise<IssuedSignedToken>;
  storeId: string | undefined;
  /** Local runs: a development store's read-write token, used in place of OIDC. */
  readWriteToken?: string;
  now?: () => number;
};

/** `getSignedToken` for handleUploadPresigned: checks the session, then asks the API. */
export function closetSignedToken(deps: ClosetTokenDeps) {
  const now = deps.now ?? Date.now;
  return async (pathname: string): Promise<SignedToken> => {
    if (!(await deps.userId())) throw new NotSignedIn();
    if (!isClosetUploadPathname(pathname) || !(await deps.mayUpload(pathname))) {
      throw new NotAClosetPath();
    }
    const allowedContentTypes = [...SELFIE_CONTENT_TYPES];
    const token = await deps.issue({
      pathname,
      operations: ["put"],
      allowedContentTypes,
      maximumSizeInBytes: MAX_SELFIE_BYTES,
      validUntil: now() + TOKEN_VALIDITY_MS,
      ...(deps.readWriteToken
        ? { token: deps.readWriteToken }
        : deps.storeId
          ? { storeId: deps.storeId }
          : {}),
    });
    return {
      token,
      urlOptions: {
        allowedContentTypes,
        maximumSizeInBytes: MAX_SELFIE_BYTES,
        validUntil: now() + URL_VALIDITY_MS,
        addRandomSuffix: false,
        allowOverwrite: false,
        // the API deletes it once read; this is one more net under the daily sweep
        ttlDays: 2,
      },
    };
  };
}

/** The status a failed token request answers with. */
export function closetUploadErrorStatus(error: unknown): number {
  if (error instanceof NotSignedIn) return 401;
  if (error instanceof NotAClosetPath) return 403;
  if (error instanceof CheckUnreachable) return 502;
  return 400;
}

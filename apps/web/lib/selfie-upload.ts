/**
 * The server half of a selfie upload: a presigned PUT URL for one pathname.
 *
 * Vercel Blob's `handleUpload` needs a long-lived read-write token; this store
 * is reached by OIDC, so we use `handleUploadPresigned` with a signed token
 * scoped to the one pathname, 'put' only, images only, 10 MB, a few minutes.
 */
import type { IssuedSignedToken, IssueSignedTokenOptions } from "@vercel/blob";
import type { HandleUploadPresignedOptions } from "@vercel/blob/client";
import {
  isSelfiePathname,
  MAX_SELFIE_BYTES,
  SELFIE_CONTENT_TYPES,
} from "./selfie";

/** How long the delegation lives, and the one URL made from it. */
export const TOKEN_VALIDITY_MS = 5 * 60 * 1000;
export const URL_VALIDITY_MS = 2 * 60 * 1000;

export class NotSignedIn extends Error {
  constructor() {
    super("Not signed in");
  }
}

export class NotASelfiePath extends Error {
  constructor() {
    super("Not a selfie pathname");
  }
}

type SignedToken = Awaited<ReturnType<HandleUploadPresignedOptions["getSignedToken"]>>;

export type SelfieTokenDeps = {
  userId: () => Promise<string | null>;
  issue: (options: IssueSignedTokenOptions) => Promise<IssuedSignedToken>;
  storeId: string | undefined;
  /** Local runs: a development store's read-write token, used in place of OIDC. */
  readWriteToken?: string;
  now?: () => number;
};

/** `getSignedToken` for handleUploadPresigned: checks the session and the path. */
export function selfieSignedToken(deps: SelfieTokenDeps) {
  const now = deps.now ?? Date.now;
  return async (pathname: string): Promise<SignedToken> => {
    const userId = await deps.userId();
    if (!userId) throw new NotSignedIn();
    if (!isSelfiePathname(pathname, userId)) throw new NotASelfiePath();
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
        // the API deletes it at once; this is one more net under the daily sweep
        ttlDays: 1,
      },
    };
  };
}

/**
 * handleUploadPresigned refuses to run without a webhook public key, though it
 * only uses one to verify upload-completed callbacks. We ask for none and turn
 * every callback away before the SDK sees it, so a stand-in is safe when
 * BLOB_WEBHOOK_PUBLIC_KEY is not set.
 */
export const NO_CALLBACKS_KEY = "unused-no-upload-callbacks";

export function isTokenRequest(body: unknown): boolean {
  return (
    typeof body === "object" &&
    body !== null &&
    (body as { type?: unknown }).type === "blob.generate-presigned-url"
  );
}

/** The status a failed token request answers with. */
export function uploadErrorStatus(error: unknown): number {
  if (error instanceof NotSignedIn) return 401;
  if (error instanceof NotASelfiePath) return 403;
  return 400;
}

/**
 * Where a selfie goes in the private Blob store, and what may go there.
 *
 * The chat app uploads to `selfies/{clerkUserId}/{uuid}`; the API takes only
 * that prefix for the signed-in user, reads the selfie once and deletes it
 * (with a daily sweep as a safety net). Shared by the browser and the server.
 */

export const SELFIE_PREFIX = "selfies/";
export const MAX_SELFIE_BYTES = 10 * 1024 * 1024;
export const SELFIE_CONTENT_TYPES = [
  "image/jpeg",
  "image/png",
  "image/webp",
  "image/heic",
  "image/heif",
] as const;

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

function usableOwner(userId: string): boolean {
  return /^[A-Za-z0-9_-]{1,200}$/.test(userId);
}

export function selfiePathname(userId: string, id: string): string {
  if (!usableOwner(userId)) throw new Error("not a usable user id");
  if (!UUID.test(id)) throw new Error("not a uuid");
  return `${SELFIE_PREFIX}${userId}/${id}`;
}

/** True for exactly selfies/{userId}/{uuid}: nothing more, nothing less. */
export function isSelfiePathname(pathname: string, userId: string): boolean {
  if (!usableOwner(userId)) return false;
  const prefix = `${SELFIE_PREFIX}${userId}/`;
  return pathname.startsWith(prefix) && UUID.test(pathname.slice(prefix.length));
}

export function isSelfieContentType(contentType: string): boolean {
  return (SELFIE_CONTENT_TYPES as readonly string[]).includes(contentType.toLowerCase());
}

/**
 * The names this app reads. Vercel injects them with our own prefixes, so Clerk
 * and Blob get their keys passed explicitly instead of through the SDKs' default
 * names (CLERK_SECRET_KEY, NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY, BLOB_STORE_ID).
 */

export const DEFAULT_API_URL = "http://127.0.0.1:8010";

/** The shopper API: the services binding on Vercel, the local container otherwise. */
export function apiUrl(env: NodeJS.ProcessEnv = process.env): string {
  const raw = env.API_URL?.trim() || DEFAULT_API_URL;
  return raw.replace(/\/+$/, "");
}

/** Inlined into the client bundle at build time: the publishable key is public. */
export const clerkPublishableKey =
  process.env.NEXT_PUBLIC_COOLHUNTER_AUTHENTICATION_CLERK_PUBLISHABLE_KEY;

export function clerkSecretKey(env: NodeJS.ProcessEnv = process.env): string | undefined {
  return env.COOLHUNTER_AUTHENTICATION_CLERK_SECRET_KEY || undefined;
}

export function blobStoreId(env: NodeJS.ProcessEnv = process.env): string | undefined {
  return env.COOLHUNTER_BLOB_STORE_ID || undefined;
}

/** Local runs only: a development store's read-write token, since OIDC exists only on Vercel. */
export function blobReadWriteToken(env: NodeJS.ProcessEnv = process.env): string | undefined {
  return env.COOLHUNTER_BLOB_READ_WRITE_TOKEN || undefined;
}

export function cronSecret(env: NodeJS.ProcessEnv = process.env): string | undefined {
  return env.CRON_SECRET || undefined;
}

/** What the queue consumer shows the API's internal read; never the cron's secret. */
export function closetReadSecret(env: NodeJS.ProcessEnv = process.env): string | undefined {
  return env.CLOSET_READ_SECRET || undefined;
}

/** Unset in practice: the selfie route asks for no upload-completed callback. */
export function blobWebhookPublicKey(env: NodeJS.ProcessEnv = process.env): string | undefined {
  return env.BLOB_WEBHOOK_PUBLIC_KEY || undefined;
}

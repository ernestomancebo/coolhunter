/**
 * The reading queue: one message per photo, holding the garment id and our
 * signature of it, nothing else. On Vercel it goes through Vercel Queues to app/api/queues/read-garment;
 * locally there is no queue, so the photos are read after the answer is sent.
 */
import { createHmac, timingSafeEqual } from "node:crypto";
import { send } from "@vercel/queue";
import { after } from "next/server";
import { OIDC_HEADER } from "./backend";
import { isGarmentId } from "./closet";
import { apiUrl, closetReadSecret } from "./env";

export const READ_TOPIC = "closet-read";

const LOCAL_TRIES = 4;
const LOCAL_WAIT_MS = 2000;

export type ReadMessage = { garmentId: string; sig: string };

/** Under a key of its own, so a signature is never made with the bearer itself. */
function signature(garmentId: string, secret: string): string {
  const key = createHmac("sha256", secret).update("closet-read-msg").digest();
  return createHmac("sha256", key).update(garmentId).digest("hex");
}

function signed(garmentId: string, secret: string | undefined): ReadMessage {
  if (!secret) throw new Error("CLOSET_READ_SECRET is not set");
  return { garmentId, sig: signature(garmentId, secret) };
}

function isOurs(garmentId: string, sig: unknown, secret: string): boolean {
  if (typeof sig !== "string") return false;
  const given = Buffer.from(sig);
  const expected = Buffer.from(signature(garmentId, secret));
  return given.length === expected.length && timingSafeEqual(given, expected);
}

export type ReadDeps = {
  secret: string | undefined;
  apiUrl: string;
  oidc: string | null;
  fetchImpl?: typeof fetch;
};

/**
 * Has the API read one message's garment. Throws to ask for the message again;
 * a message that names no garment, or that we did not sign, is dropped.
 */
export async function readMessage(message: unknown, deps: ReadDeps): Promise<void> {
  const { garmentId: id, sig } = (message ?? {}) as Partial<Record<keyof ReadMessage, unknown>>;
  if (typeof id !== "string" || !isGarmentId(id)) return;
  if (!deps.secret) throw new Error("CLOSET_READ_SECRET is not set");
  // the queue SDK authenticates no delivery, so the message has to
  if (!isOurs(id, sig, deps.secret)) return;
  const headers = new Headers({
    authorization: `Bearer ${deps.secret}`,
    accept: "application/json",
    "content-type": "application/json",
  });
  if (deps.oidc) headers.set(OIDC_HEADER, deps.oidc);
  const response = await (deps.fetchImpl ?? fetch)(`${deps.apiUrl}/internal/closet/read`, {
    method: "POST",
    headers,
    body: JSON.stringify({ garment_id: id }),
    // the secret is for our API alone
    redirect: "error",
    cache: "no-store",
  });
  if (!response.ok) throw new Error(`the read answered ${response.status}`);
  const { outcome } = (await response.json()) as { outcome?: unknown };
  if (outcome !== "done") throw new Error("the photo is to be read again");
}

/** Seconds before the next delivery: 15, 30, then every minute. */
export function retryReading(deliveryCount: number): number {
  return Math.min(60, 15 * 2 ** (deliveryCount - 1));
}

async function readLocally(ids: string[]): Promise<void> {
  const deps = { secret: closetReadSecret(), apiUrl: apiUrl(), oidc: null };
  for (const garmentId of ids) {
    for (let attempt = 1; attempt <= LOCAL_TRIES; attempt++) {
      try {
        await readMessage(signed(garmentId, deps.secret), deps);
        break;
      } catch {
        if (attempt === LOCAL_TRIES) console.warn("closet: a photo was left unread");
        else await new Promise((resolve) => setTimeout(resolve, attempt * LOCAL_WAIT_MS));
      }
    }
  }
}

/**
 * Asks for each garment to be read. A message that cannot be sent is not an
 * error for the person: the closet offers "Try again" on a garment still queued.
 */
export async function queueReading(ids: string[]): Promise<void> {
  if (!process.env.VERCEL) {
    after(() => readLocally(ids));
    return;
  }
  const secret = closetReadSecret();
  const sent = await Promise.allSettled(
    ids.map(async (garmentId) => send(READ_TOPIC, signed(garmentId, secret))),
  );
  const lost = sent.filter((result) => result.status === "rejected").length;
  // counted only: the error could name the garment
  if (lost) console.warn(`closet: ${lost} reading message(s) not sent`);
}

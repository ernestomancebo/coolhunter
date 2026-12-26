/**
 * The reading queue: one message per photo, holding the garment id and nothing
 * else. On Vercel it goes through Vercel Queues to app/api/queues/read-garment;
 * locally there is no queue, so the photos are read after the answer is sent.
 */
import { send } from "@vercel/queue";
import { after } from "next/server";
import { OIDC_HEADER } from "./backend";
import { isGarmentId } from "./closet";
import { apiUrl, closetReadSecret } from "./env";

export const READ_TOPIC = "closet-read";

const LOCAL_TRIES = 4;
const LOCAL_WAIT_MS = 2000;

export type ReadDeps = {
  secret: string | undefined;
  apiUrl: string;
  oidc: string | null;
  fetchImpl?: typeof fetch;
};

/**
 * Has the API read one message's garment. Throws to ask for the message again;
 * a message that names no garment is dropped.
 */
export async function readMessage(message: unknown, deps: ReadDeps): Promise<void> {
  const id = (message as { garmentId?: unknown } | null)?.garmentId;
  if (typeof id !== "string" || !isGarmentId(id)) return;
  if (!deps.secret) throw new Error("CLOSET_READ_SECRET is not set");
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
        await readMessage({ garmentId }, deps);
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
  const sent = await Promise.allSettled(ids.map((garmentId) => send(READ_TOPIC, { garmentId })));
  const lost = sent.filter((result) => result.status === "rejected").length;
  // counted only: the error could name the garment
  if (lost) console.warn(`closet: ${lost} reading message(s) not sent`);
}

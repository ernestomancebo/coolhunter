import { closetPath, toShopper } from "@/lib/api-route";
import { isGarmentId } from "@/lib/closet";
import { queueReading } from "@/lib/closet-queue";

export const dynamic = "force-dynamic";
// local runs read the photos after the answer, within this route's time
export const maxDuration = 300;

/** The API marks them queued and says which need a message. */
export async function POST(request: Request): Promise<Response> {
  const upstream = await toShopper(request, closetPath("/garments/queue"));
  if (!upstream.ok) return upstream;
  const body = (await upstream
    .clone()
    .json()
    .catch(() => null)) as { queued?: unknown } | null;
  const queued: unknown[] = Array.isArray(body?.queued) ? body.queued : [];
  await queueReading(queued.filter((id) => typeof id === "string").filter(isGarmentId));
  return upstream;
}

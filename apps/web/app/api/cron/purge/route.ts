import { purge } from "@/lib/cron";
import { apiUrl, cronSecret } from "@/lib/env";

export const dynamic = "force-dynamic";
export const maxDuration = 300;

export async function GET(request: Request): Promise<Response> {
  return purge(request, { secret: cronSecret(), apiUrl: apiUrl() });
}

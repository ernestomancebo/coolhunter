import { toShopper } from "@/lib/api-route";

export const dynamic = "force-dynamic";

/** Only the ids go to the API; nothing else from the browser's query string does. */
export async function GET(request: Request): Promise<Response> {
  const ids = new URL(request.url).searchParams.get("ids");
  const query = ids === null ? "" : `?${new URLSearchParams({ ids }).toString()}`;
  return toShopper(request, `/v1/fragrances${query}`);
}

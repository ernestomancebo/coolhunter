import { toShopper } from "@/lib/api-route";

export const dynamic = "force-dynamic";

/** Only ids and country go to the API; nothing else from the browser's query string does. */
export async function GET(request: Request): Promise<Response> {
  const incoming = new URL(request.url).searchParams;
  const outgoing = new URLSearchParams();
  for (const name of ["ids", "country"]) {
    const value = incoming.get(name);
    if (value !== null) outgoing.set(name, value);
  }
  const query = outgoing.toString();
  return toShopper(request, `/v1/products${query ? `?${query}` : ""}`);
}

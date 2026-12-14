import { toShopper } from "@/lib/api-route";

export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<Response> {
  return toShopper(request, `/v1/products${new URL(request.url).search}`);
}

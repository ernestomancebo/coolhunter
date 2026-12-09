import { toShopper } from "@/lib/api-route";

export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<Response> {
  return toShopper(request, "/v1/conversations");
}

export async function POST(request: Request): Promise<Response> {
  return toShopper(request, "/v1/conversations");
}

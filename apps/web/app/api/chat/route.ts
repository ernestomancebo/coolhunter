import { toShopper } from "@/lib/api-route";

export const dynamic = "force-dynamic";
// a colour study turn reads a selfie and runs MediaPipe in the API
export const maxDuration = 60;

export async function POST(request: Request): Promise<Response> {
  return toShopper(request, "/v1/chat");
}

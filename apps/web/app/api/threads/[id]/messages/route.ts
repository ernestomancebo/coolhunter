import { threadPath, toShopper } from "@/lib/api-route";
import { problem } from "@/lib/problem";

export const dynamic = "force-dynamic";

export async function GET(
  request: Request,
  { params }: { params: Promise<{ id: string }> },
): Promise<Response> {
  const path = threadPath((await params).id, "/messages");
  return path ? toShopper(request, path) : problem(404, "Not Found");
}

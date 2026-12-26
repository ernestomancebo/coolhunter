import { rolePath, toShopper } from "@/lib/api-route";
import { problem } from "@/lib/problem";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ role: string }> };

export async function PUT(request: Request, { params }: Context): Promise<Response> {
  const path = rolePath((await params).role);
  return path ? toShopper(request, path) : problem(404, "Not Found");
}

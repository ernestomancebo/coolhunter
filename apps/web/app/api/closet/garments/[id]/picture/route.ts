import { garmentPath, toShopper } from "@/lib/api-route";
import { problem } from "@/lib/problem";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ id: string }> };

async function toGarment(request: Request, { params }: Context): Promise<Response> {
  const path = garmentPath((await params).id, "/picture");
  return path ? toShopper(request, path) : problem(404, "Not Found");
}

export const GET = toGarment;

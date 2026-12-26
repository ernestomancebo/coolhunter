import { garmentPath, toShopper } from "@/lib/api-route";
import { problem } from "@/lib/problem";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ id: string }> };

async function toGarment(request: Request, { params }: Context): Promise<Response> {
  const path = garmentPath((await params).id);
  return path ? toShopper(request, path) : problem(404, "Not Found");
}

export const PATCH = toGarment;
export const DELETE = toGarment;

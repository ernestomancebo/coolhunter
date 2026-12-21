import { searchPagesPath, toShopper } from "@/lib/api-route";
import { problem } from "@/lib/problem";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ id: string; searchId: string }> };

/** A recorded search's next catalog batch: the body is only `{cursor}`, checked by the API. */
export async function POST(request: Request, { params }: Context): Promise<Response> {
  const { id, searchId } = await params;
  const path = searchPagesPath(id, searchId);
  return path ? toShopper(request, path) : problem(404, "Not Found");
}

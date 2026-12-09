import { conversationPath, toShopper } from "@/lib/api-route";
import { problem } from "@/lib/problem";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ id: string }> };

async function toConversation(request: Request, { params }: Context): Promise<Response> {
  const path = conversationPath((await params).id);
  return path ? toShopper(request, path) : problem(404, "Not Found");
}

export const PATCH = toConversation;
export const DELETE = toConversation;

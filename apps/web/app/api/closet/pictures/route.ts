import { closetPath, toShopper } from "@/lib/api-route";

export const dynamic = "force-dynamic";

export const PUT = (request: Request) => toShopper(request, closetPath("/pictures"));

import { closetPath, toShopper } from "@/lib/api-route";

export const dynamic = "force-dynamic";

export const GET = (request: Request) => toShopper(request, closetPath("/status"));

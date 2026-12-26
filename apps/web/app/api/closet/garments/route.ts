import { closetPath, toShopper } from "@/lib/api-route";

export const dynamic = "force-dynamic";

export const POST = (request: Request) => toShopper(request, closetPath("/garments"));

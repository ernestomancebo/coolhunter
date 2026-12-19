import { profilePath, toShopper } from "@/lib/api-route";

export const dynamic = "force-dynamic";

export const GET = (request: Request) => toShopper(request, profilePath("/colour-study"));
export const POST = (request: Request) => toShopper(request, profilePath("/colour-study"));
export const DELETE = (request: Request) => toShopper(request, profilePath("/colour-study"));

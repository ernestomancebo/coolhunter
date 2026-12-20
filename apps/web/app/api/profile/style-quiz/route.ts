import { profilePath, toShopper } from "@/lib/api-route";

export const dynamic = "force-dynamic";

export const GET = (request: Request) => toShopper(request, profilePath("/style-quiz"));
export const PUT = (request: Request) => toShopper(request, profilePath("/style-quiz"));
export const DELETE = (request: Request) => toShopper(request, profilePath("/style-quiz"));

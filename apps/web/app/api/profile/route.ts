import { profilePath, toShopper } from "@/lib/api-route";

export const dynamic = "force-dynamic";

export const GET = (request: Request) => toShopper(request, profilePath());
export const PATCH = (request: Request) => toShopper(request, profilePath());
export const DELETE = (request: Request) => toShopper(request, profilePath());

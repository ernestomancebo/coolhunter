import { profilePath, toShopper } from "@/lib/api-route";
export const dynamic = "force-dynamic";
export const PUT = (request: Request) => toShopper(request, profilePath("/scents"));
export const DELETE = (request: Request) => toShopper(request, profilePath("/scents"));

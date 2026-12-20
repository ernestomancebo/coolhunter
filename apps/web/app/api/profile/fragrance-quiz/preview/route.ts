import { profilePath, toShopper } from "@/lib/api-route";
export const dynamic = "force-dynamic";
export const POST = (request: Request) =>
  toShopper(request, profilePath("/fragrance-quiz/preview"));

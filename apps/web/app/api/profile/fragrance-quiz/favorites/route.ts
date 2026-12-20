import { profilePath, toShopper } from "@/lib/api-route";
export const dynamic = "force-dynamic";
export const GET = (request: Request) => {
  const query = new URL(request.url).searchParams.get("q") ?? "";
  return toShopper(
    request,
    profilePath(`/fragrance-quiz/favorites?q=${encodeURIComponent(query)}`),
  );
};

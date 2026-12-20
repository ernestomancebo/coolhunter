import { auth } from "@clerk/nextjs/server";
import { redirect } from "next/navigation";
import { FragranceQuizFlow } from "@/components/fragrance-quiz/fragrance-quiz-flow";
import { ProfileLoadErrorPage } from "@/components/profile/profile-error";
import { getFragranceQuizDefinition } from "@/lib/profile-server";
export const dynamic = "force-dynamic";
export default async function FragranceQuizPage() {
  const { userId } = await auth();
  if (!userId) redirect("/sign-in");
  const definition = await getFragranceQuizDefinition();
  return definition ? <FragranceQuizFlow definition={definition} /> : <ProfileLoadErrorPage />;
}

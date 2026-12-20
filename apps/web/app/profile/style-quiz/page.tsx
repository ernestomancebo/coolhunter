import { auth } from "@clerk/nextjs/server";
import { redirect } from "next/navigation";
import { ProfileLoadErrorPage } from "@/components/profile/profile-error";
import { StyleQuizFlow } from "@/components/style-quiz/style-quiz-flow";
import { shouldOnboard } from "@/lib/onboarding";
import { currentProfile, currentQuizDefinition } from "@/lib/profile-server";

export const dynamic = "force-dynamic";

export default async function StyleQuizPage() {
  const { userId } = await auth();
  if (!userId) redirect("/sign-in");
  const [profile, definition] = await Promise.all([currentProfile(), currentQuizDefinition()]);
  // Either one unreadable shows the error with a retry: sending the user away would hide it.
  if (profile === null || definition === null) return <ProfileLoadErrorPage />;
  if (shouldOnboard(profile)) redirect("/onboarding");
  return <StyleQuizFlow definition={definition} />;
}

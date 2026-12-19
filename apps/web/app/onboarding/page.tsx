import { auth } from "@clerk/nextjs/server";
import { redirect } from "next/navigation";
import { OnboardingFlow } from "@/components/onboarding/onboarding-flow";
import { shouldOnboard } from "@/lib/onboarding";
import { currentProfile } from "@/lib/profile-server";

export const dynamic = "force-dynamic";

export default async function OnboardingPage() {
  const { userId } = await auth();
  if (!userId) redirect("/sign-in");
  const profile = await currentProfile();
  // Onboarded users (and anyone whose profile could not be read) go to the dashboard.
  if (profile === null || !shouldOnboard(profile)) redirect("/chat");
  return <OnboardingFlow initial={profile} />;
}

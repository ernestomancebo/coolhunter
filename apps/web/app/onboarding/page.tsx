import { auth } from "@clerk/nextjs/server";
import { redirect } from "next/navigation";
import { OnboardingFlow } from "@/components/onboarding/onboarding-flow";
import { mayStayOnOnboarding } from "@/lib/onboarding";
import { currentProfile } from "@/lib/profile-server";

export const dynamic = "force-dynamic";

export default async function OnboardingPage() {
  const { userId } = await auth();
  if (!userId) redirect("/sign-in");
  const profile = await currentProfile();
  // Anyone with a record (and anyone whose profile could not be read) goes to the dashboard; a reload mid-flow stays.
  if (profile === null || !mayStayOnOnboarding(profile)) redirect("/chat");
  return <OnboardingFlow initial={profile} />;
}

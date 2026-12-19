import { auth } from "@clerk/nextjs/server";
import { redirect } from "next/navigation";
import { ProfileLoadErrorPage } from "@/components/profile/profile-error";
import { ProfilePage } from "@/components/profile/profile-page";
import { shouldOnboard } from "@/lib/onboarding";
import { currentProfile } from "@/lib/profile-server";

export const dynamic = "force-dynamic";

export default async function Profile() {
  const { userId } = await auth();
  if (!userId) redirect("/sign-in");
  const profile = await currentProfile();
  // A profile that cannot be read shows an error with a retry: sending the user away would hide it.
  if (profile === null) return <ProfileLoadErrorPage />;
  if (shouldOnboard(profile)) redirect("/onboarding");
  return <ProfilePage initial={profile} />;
}

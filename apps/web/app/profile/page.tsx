import { auth } from "@clerk/nextjs/server";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { ProfileLoadErrorPage } from "@/components/profile/profile-error";
import { ProfilePage } from "@/components/profile/profile-page";
import { currentClosetStatus } from "@/lib/closet-server";
import { shouldOnboard } from "@/lib/onboarding";
import { currentProfile } from "@/lib/profile-server";
import { SIDEBAR_COOKIE, isCollapsed } from "@/lib/sidebar";

export const dynamic = "force-dynamic";

export default async function Profile() {
  const { userId } = await auth();
  if (!userId) redirect("/sign-in");
  const collapsed = isCollapsed((await cookies()).get(SIDEBAR_COOKIE)?.value);
  const [profile, closet] = await Promise.all([currentProfile(), currentClosetStatus()]);
  // A profile that cannot be read shows an error with a retry: sending the user away would hide it.
  if (profile === null) return <ProfileLoadErrorPage collapsed={collapsed} closet={closet} />;
  if (shouldOnboard(profile)) redirect("/onboarding");
  return <ProfilePage initial={profile} collapsed={collapsed} closet={closet} />;
}

import { auth } from "@clerk/nextjs/server";
import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { ClosetLoadError } from "@/components/closet/closet-load-error";
import { ClosetPage } from "@/components/closet/closet-page";
import { DashboardShell } from "@/components/dashboard-shell";
import { currentCloset } from "@/lib/closet-server";
import { incompleteFor } from "@/lib/dashboard";
import { currentProfile } from "@/lib/profile-server";
import { isCollapsed, SIDEBAR_COOKIE } from "@/lib/sidebar";

export const dynamic = "force-dynamic";

export default async function MyClosetPage() {
  const { userId } = await auth();
  if (!userId) redirect("/sign-in");
  const collapsed = isCollapsed((await cookies()).get(SIDEBAR_COOKIE)?.value);
  const [closet, profile] = await Promise.all([currentCloset(), currentProfile()]);
  if (closet === "off") notFound();
  const incomplete = incompleteFor(profile);
  if (closet === null) {
    return (
      <DashboardShell
        active="closet"
        incomplete={incomplete}
        collapsed={collapsed}
        closet={{ enabled: true, to_check: 0 }}
      >
        <ClosetLoadError title="My closet" returnTo="/chat" />
      </DashboardShell>
    );
  }
  return <ClosetPage initial={closet} incomplete={incomplete} collapsed={collapsed} />;
}

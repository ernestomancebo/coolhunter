import { auth } from "@clerk/nextjs/server";
import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { ClosetLoadError } from "@/components/closet/closet-load-error";
import { Reveal } from "@/components/closet/reveal";
import { DashboardShell } from "@/components/dashboard-shell";
import { unanswered } from "@/lib/closet-groups";
import { currentCloset } from "@/lib/closet-server";
import { incompleteFor } from "@/lib/dashboard";
import { currentProfile } from "@/lib/profile-server";
import { isCollapsed, SIDEBAR_COOKIE } from "@/lib/sidebar";

export const dynamic = "force-dynamic";

export default async function CleanupPage() {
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
        <ClosetLoadError title="Closet cleanup" returnTo="/chat" />
      </DashboardShell>
    );
  }
  if (!closet.garments.length || closet.garments.some(unanswered)) {
    redirect("/closet/add?from=cleanup");
  }
  return <Reveal initial={closet} incomplete={incomplete} collapsed={collapsed} />;
}

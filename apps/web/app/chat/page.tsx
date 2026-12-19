import { UserButton } from "@clerk/nextjs";
import { redirect } from "next/navigation";
import { ShopperRuntime } from "@/components/shopper-runtime";
import { Conversation } from "@/components/conversation";
import { ConversationList } from "@/components/conversation-list";
import { DashboardShell } from "@/components/dashboard-shell";
import { incompleteFor } from "@/lib/dashboard";
import { shouldOnboard } from "@/lib/onboarding";
import { currentProfile } from "@/lib/profile-server";

export const dynamic = "force-dynamic";

export default async function Home() {
  // A failed profile read opens the chat: the onboarding never blocks it.
  const profile = await currentProfile();
  if (shouldOnboard(profile)) redirect("/onboarding");
  return (
    <ShopperRuntime>
      <DashboardShell
        active="chat"
        incomplete={incompleteFor(profile)}
        conversations={<ConversationList />}
      >
        <main className="flex h-full min-h-0 flex-col">
          <header className="flex items-center justify-between border-b border-neutral-200 px-4 py-2 dark:border-neutral-800">
            <h1 className="font-semibold">Coolhunter shopper</h1>
            <UserButton />
          </header>
          <div className="min-h-0 flex-1">
            <Conversation />
          </div>
        </main>
      </DashboardShell>
    </ShopperRuntime>
  );
}

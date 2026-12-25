import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { ShopperRuntime } from "@/components/shopper-runtime";
import { Conversation } from "@/components/conversation";
import { ConversationList } from "@/components/conversation-list";
import { DashboardShell } from "@/components/dashboard-shell";
import { NewChatButton } from "@/components/new-chat-button";
import { incompleteFor } from "@/lib/dashboard";
import { shouldOnboard } from "@/lib/onboarding";
import { currentProfile } from "@/lib/profile-server";
import { SIDEBAR_COOKIE, isCollapsed } from "@/lib/sidebar";
import { chatEmptyProps } from "@/lib/starter-prompts";

export const dynamic = "force-dynamic";

export default async function Home() {
  // A failed profile read opens the chat: the onboarding never blocks it.
  const profile = await currentProfile();
  if (shouldOnboard(profile)) redirect("/onboarding");
  const collapsed = isCollapsed((await cookies()).get(SIDEBAR_COOKIE)?.value);
  return (
    <ShopperRuntime>
      <DashboardShell
        active="chat"
        incomplete={incompleteFor(profile)}
        collapsed={collapsed}
        conversations={<ConversationList />}
        newChat={<NewChatButton />}
      >
        <main className="flex h-full min-h-0 flex-col">
          <header className="flex items-center justify-between border-b border-line px-4 py-2">
            <h1 className="font-semibold">Coolhunter shopper</h1>
          </header>
          <div className="min-h-0 flex-1">
            <Conversation {...chatEmptyProps(profile)} />
          </div>
        </main>
      </DashboardShell>
    </ShopperRuntime>
  );
}

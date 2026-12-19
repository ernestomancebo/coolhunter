import { UserButton } from "@clerk/nextjs";
import { redirect } from "next/navigation";
import { ShopperRuntime } from "@/components/shopper-runtime";
import { Conversation } from "@/components/conversation";
import { ConversationList } from "@/components/conversation-list";
import { shouldOnboard } from "@/lib/onboarding";
import { currentProfile } from "@/lib/profile-server";

export const dynamic = "force-dynamic";

export default async function Home() {
  // A failed profile read opens the chat: the onboarding never blocks it.
  if (shouldOnboard(await currentProfile())) redirect("/onboarding");
  return (
    <ShopperRuntime>
      <div className="grid h-dvh grid-cols-1 md:grid-cols-[16rem_1fr]">
        <nav aria-label="Conversations" className="hidden overflow-y-auto border-r border-neutral-200 p-3 md:block dark:border-neutral-800">
          <ConversationList />
        </nav>
        <main className="flex min-h-0 flex-col">
          <header className="flex items-center justify-between border-b border-neutral-200 px-4 py-2 dark:border-neutral-800">
            <h1 className="font-semibold">Coolhunter shopper</h1>
            <UserButton />
          </header>
          <div className="min-h-0 flex-1">
            <Conversation />
          </div>
        </main>
      </div>
    </ShopperRuntime>
  );
}

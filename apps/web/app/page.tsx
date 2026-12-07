import { UserButton } from "@clerk/nextjs";
import { ShopperRuntime } from "@/components/shopper-runtime";
import { Thread } from "@/components/thread";
import { ThreadList } from "@/components/thread-list";

export const dynamic = "force-dynamic";

export default function Home() {
  return (
    <ShopperRuntime>
      <div className="grid h-dvh grid-cols-1 md:grid-cols-[16rem_1fr]">
        <nav aria-label="Conversations" className="hidden overflow-y-auto border-r border-neutral-200 p-3 md:block dark:border-neutral-800">
          <ThreadList />
        </nav>
        <main className="flex min-h-0 flex-col">
          <header className="flex items-center justify-between border-b border-neutral-200 px-4 py-2 dark:border-neutral-800">
            <h1 className="font-semibold">Coolhunter shopper</h1>
            <UserButton />
          </header>
          <div className="min-h-0 flex-1">
            <Thread />
          </div>
        </main>
      </div>
    </ShopperRuntime>
  );
}

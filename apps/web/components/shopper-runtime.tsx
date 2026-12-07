"use client";

import { AssistantChatTransport, useChatRuntime } from "@assistant-ui/ai-sdk";
import { AssistantRuntimeProvider, useAui, useRemoteThreadListRuntime } from "@assistant-ui/react";
import { type ReactNode, useMemo } from "react";
import { shopperHistory, shopperThreadList } from "@/lib/threads";

/**
 * The AI SDK runtime pointed at /api/chat, inside a thread list backed by the
 * shopper API. Each thread loads its history from /api/threads/{id}/messages.
 */
export function ShopperRuntime({ children }: { children: ReactNode }) {
  const threadList = useMemo(() => shopperThreadList(), []);
  const transport = useMemo(() => new AssistantChatTransport({ api: "/api/chat" }), []);

  const runtime = useRemoteThreadListRuntime({
    adapter: threadList,
    runtimeHook: function ShopperThread() {
      const aui = useAui();
      const history = useMemo(
        () => shopperHistory(() => aui.threadListItem.getState().remoteId ?? undefined),
        [aui],
      );
      return useChatRuntime({ transport, adapters: { history } });
    },
  });

  return <AssistantRuntimeProvider runtime={runtime}>{children}</AssistantRuntimeProvider>;
}

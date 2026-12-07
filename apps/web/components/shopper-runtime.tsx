"use client";

import { AssistantChatTransport, useChatRuntime } from "@assistant-ui/ai-sdk";
import { AssistantRuntimeProvider, useAui, useRemoteThreadListRuntime } from "@assistant-ui/react";
import { useAuth } from "@clerk/nextjs";
import { uploadPresigned } from "@vercel/blob/client";
import { type ReactNode, useMemo } from "react";
import { SelfieAttachmentAdapter } from "@/lib/selfie-attachments";
import { shopperHistory, shopperThreadList } from "@/lib/threads";

/**
 * The AI SDK runtime pointed at /api/chat, inside a thread list backed by the
 * shopper API. Each thread loads its history from /api/threads/{id}/messages.
 */
export function ShopperRuntime({ children }: { children: ReactNode }) {
  const { userId } = useAuth();
  const threadList = useMemo(() => shopperThreadList(), []);
  const transport = useMemo(() => new AssistantChatTransport({ api: "/api/chat" }), []);
  const attachments = useMemo(
    () => new SelfieAttachmentAdapter(() => userId, uploadPresigned),
    [userId],
  );

  const runtime = useRemoteThreadListRuntime({
    adapter: threadList,
    runtimeHook: function ShopperThread() {
      const aui = useAui();
      const history = useMemo(
        () => shopperHistory(() => aui.threadListItem.getState().remoteId ?? undefined),
        [aui],
      );
      return useChatRuntime({ transport, adapters: { attachments, history } });
    },
  });

  return <AssistantRuntimeProvider runtime={runtime}>{children}</AssistantRuntimeProvider>;
}

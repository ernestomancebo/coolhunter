"use client";

import { AssistantChatTransport, useChatRuntime } from "@assistant-ui/ai-sdk";
import { AssistantRuntimeProvider, useAui, useRemoteThreadListRuntime } from "@assistant-ui/react";
import { useAuth } from "@clerk/nextjs";
import { uploadPresigned } from "@vercel/blob/client";
import { type ReactNode, useMemo } from "react";
import { SelfieAttachmentAdapter } from "@/lib/selfie-attachments";
import { shopperConversationList, shopperHistory } from "@/lib/conversations";

/**
 * The AI SDK runtime pointed at /api/chat, inside a conversation list backed by the
 * shopper API. Each conversation loads its history from /api/conversations/{id}/messages.
 */
export function ShopperRuntime({ children }: { children: ReactNode }) {
  const { userId } = useAuth();
  const conversationList = useMemo(() => shopperConversationList(), []);
  const transport = useMemo(() => new AssistantChatTransport({ api: "/api/chat" }), []);
  const attachments = useMemo(
    () => new SelfieAttachmentAdapter(() => userId, uploadPresigned),
    [userId],
  );

  const runtime = useRemoteThreadListRuntime({
    adapter: conversationList,
    runtimeHook: function ShopperConversation() {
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

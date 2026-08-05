import { parsePartialJson } from "@langchain/core/output_parsers";
import { useStreamContext } from "@/providers/Stream";
import { AIMessage, Checkpoint, Message } from "@langchain/langgraph-sdk";
import { getContentString } from "../utils";
import { BranchSwitcher, CommandBar } from "./shared";
import { MarkdownText } from "../markdown-text";
import { LoadExternalComponent } from "@langchain/langgraph-sdk/react-ui";
import { cn } from "@/lib/utils";
import { ToolCalls, ToolResult } from "./tool-calls";
import { MessageContentComplex } from "@langchain/core/messages";
import { isAgentInboxInterruptSchema } from "@/lib/agent-inbox-interrupt";
import { ThreadView } from "../agent-inbox";
import { GenericInterruptView } from "./generic-interrupt";
import { useArtifact } from "../artifact";
import { KnowledgeLogoSVG } from "@/components/icons/langgraph";

function CustomComponent({
  message,
  thread,
}: {
  message: Message;
  thread: ReturnType<typeof useStreamContext>;
}) {
  const artifact = useArtifact();
  const { values } = useStreamContext();
  const customComponents = values.ui?.filter(
    (ui) => ui.metadata?.message_id === message.id,
  );

  if (!customComponents?.length) return null;
  return (
    <>
      {customComponents.map((customComponent) => (
        <LoadExternalComponent
          key={customComponent.id}
          stream={thread}
          message={customComponent}
          meta={{ ui: customComponent, artifact }}
        />
      ))}
    </>
  );
}

function parseAnthropicStreamedToolCalls(
  content: MessageContentComplex[],
): AIMessage["tool_calls"] {
  const toolCallContents = content.filter((c) => c.type === "tool_use" && c.id);

  return toolCallContents.map((tc) => {
    const toolCall = tc as Record<string, any>;
    let json: Record<string, any> = {};
    if (toolCall?.input) {
      try {
        json = parsePartialJson(toolCall.input) ?? {};
      } catch {
        json = {};
      }
    }
    return {
      name: toolCall.name ?? "",
      id: toolCall.id ?? "",
      args: json,
      type: "tool_call",
    };
  });
}

interface InterruptProps {
  interruptValue?: unknown;
  isLastMessage: boolean;
  hasNoAIOrToolMessages: boolean;
}

function Interrupt({
  interruptValue,
  isLastMessage,
  hasNoAIOrToolMessages,
}: InterruptProps) {
  return (
    <>
      {isAgentInboxInterruptSchema(interruptValue) &&
        (isLastMessage || hasNoAIOrToolMessages) && (
          <ThreadView interrupt={interruptValue} />
        )}
      {interruptValue &&
        !isAgentInboxInterruptSchema(interruptValue) &&
        isLastMessage ? (
        <GenericInterruptView interrupt={interruptValue} />
      ) : null}
    </>
  );
}

export function AssistantMessage({
  message,
  isLoading,
  handleRegenerate,
  hideToolCalls,
}: {
  message: Message | undefined;
  isLoading: boolean;
  handleRegenerate: (parentCheckpoint: Checkpoint | null | undefined) => void;
  hideToolCalls: boolean;
}) {
  const content = message?.content ?? [];
  const contentString = getContentString(content);

  const thread = useStreamContext();
  const isLastMessage =
    thread.messages[thread.messages.length - 1].id === message?.id;
  const hasNoAIOrToolMessages = !thread.messages.find(
    (m) => m.type === "ai" || m.type === "tool",
  );
  const meta = message ? thread.getMessagesMetadata(message) : undefined;
  const threadInterrupt = thread.interrupt;

  const parentCheckpoint = meta?.firstSeenState?.parent_checkpoint;
  const retrievedDocs = Array.isArray(meta?.firstSeenState?.values?.retrieved_docs)
    ? (meta?.firstSeenState?.values?.retrieved_docs as any[])
    : [];
  const anthropicStreamedToolCalls = Array.isArray(content)
    ? parseAnthropicStreamedToolCalls(content)
    : undefined;

  const baseToolCalls =
    message && "tool_calls" in message && message.tool_calls
      ? message.tool_calls
      : [];
  const hasSelectedDocsToolCall = baseToolCalls.some(
    (tc) => tc.name === "selected_documents",
  );
  const toolCallsForRender =
    retrievedDocs.length && !hasSelectedDocsToolCall
      ? [
        ...baseToolCalls,
        { name: "selected_documents", args: { documents: retrievedDocs } },
      ]
      : baseToolCalls;
  const anthropicToolCallsForRender =
    anthropicStreamedToolCalls?.length && retrievedDocs.length
      ? [
        ...anthropicStreamedToolCalls,
        { name: "selected_documents", args: { documents: retrievedDocs } },
      ]
      : anthropicStreamedToolCalls;
  const toolCallsToRender =
    toolCallsForRender.length > 0 ? toolCallsForRender : anthropicToolCallsForRender;
  const hasToolCallsToRender = !!toolCallsToRender?.length;
  const isToolResult = message?.type === "tool";
  if (isToolResult && hideToolCalls) {
    return null;
  }

  return (
    <div className="group flex w-full items-start gap-3">
      {/* AI Avatar */}
      {!isToolResult && (
        <div className="ai-avatar mt-1 h-7 w-7 flex-shrink-0">
          <KnowledgeLogoSVG width={18} height={18} />
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col gap-2">
        {isToolResult ? (
          <>
            <ToolResult message={message} />
            <Interrupt
              interruptValue={threadInterrupt?.value}
              isLastMessage={isLastMessage}
              hasNoAIOrToolMessages={hasNoAIOrToolMessages}
            />
          </>
        ) : (
          <>
            {contentString.length > 0 && (
              <div
                className="py-1 leading-relaxed"
                style={{ color: "var(--chat-text-primary)" }}
              >
                <MarkdownText>{contentString}</MarkdownText>
              </div>
            )}

            {!hideToolCalls && (
              <>
                {hasToolCallsToRender && <ToolCalls toolCalls={toolCallsToRender} />}
              </>
            )}

            {message && (
              <CustomComponent
                message={message}
                thread={thread}
              />
            )}
            <Interrupt
              interruptValue={threadInterrupt?.value}
              isLastMessage={isLastMessage}
              hasNoAIOrToolMessages={hasNoAIOrToolMessages}
            />
            <div className={cn("-mt-1 flex items-center gap-1")}>
              <BranchSwitcher
                branch={meta?.branch}
                branchOptions={meta?.branchOptions}
                onSelect={(branch) => thread.setBranch(branch)}
                isLoading={isLoading}
              />
              <CommandBar
                content={contentString}
                isLoading={isLoading}
                isAiMessage={true}
                handleRegenerate={() => handleRegenerate(parentCheckpoint)}
              />
            </div>
          </>
        )}
      </div>
    </div>
  );
}

export function AssistantMessageLoading() {
  return (
    <div className="flex w-full items-start gap-3">
      {/* AI Avatar */}
      <div className="ai-avatar mt-1 h-7 w-7 flex-shrink-0">
        <KnowledgeLogoSVG width={18} height={18} />
      </div>

      <div className="flex items-center gap-1.5 py-2">
        <div
          className="h-2 w-2 rounded-full"
          style={{
            backgroundColor: "var(--chat-accent)",
            animation: "chat-pulse 1.4s ease-in-out infinite",
          }}
        />
        <div
          className="h-2 w-2 rounded-full"
          style={{
            backgroundColor: "var(--chat-accent)",
            animation: "chat-pulse 1.4s ease-in-out 0.2s infinite",
          }}
        />
        <div
          className="h-2 w-2 rounded-full"
          style={{
            backgroundColor: "var(--chat-accent)",
            animation: "chat-pulse 1.4s ease-in-out 0.4s infinite",
          }}
        />
      </div>
    </div>
  );
}

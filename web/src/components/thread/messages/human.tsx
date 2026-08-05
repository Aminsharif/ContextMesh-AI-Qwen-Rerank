import { useStreamContext } from "@/providers/Stream";
import { Message } from "@langchain/langgraph-sdk";
import { useCallback, useMemo, useState } from "react";
import { getContentString } from "../utils";
import { cn } from "@/lib/utils";
import { Textarea } from "@/components/ui/textarea";
import { BranchSwitcher, CommandBar } from "./shared";
import { MultimodalPreview } from "@/components/thread/MultimodalPreview";
import { isBase64ContentBlock } from "@/lib/multimodal-utils";
import { useThreads } from "@/providers/Thread";
import { useAuthContext } from "@/providers/Auth";

function EditableContent({
  value,
  setValue,
  onSubmit,
}: {
  value: string;
  setValue: React.Dispatch<React.SetStateAction<string>>;
  onSubmit: () => void;
}) {
  const handleKeyDown = (e: React.KeyboardEvent) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      onSubmit();
    }
  };

  return (
    <Textarea
      value={value}
      onChange={(e) => setValue(e.target.value)}
      onKeyDown={handleKeyDown}
      className="border-[var(--chat-border-strong)] bg-[var(--chat-surface)] text-[var(--chat-text-primary)] placeholder:text-[var(--chat-text-tertiary)] focus-visible:ring-[var(--chat-accent)] focus-visible:ring-1"
    />
  );
}

export function HumanMessage({
  message,
  isLoading,
  isLastHuman,
  isLastMessageOverall,
  forceContinue,
  threadStatus,
  selectedDocumentIds,
}: {
  message: Message;
  isLoading: boolean;
  isLastHuman: boolean;
  isLastMessageOverall: boolean;
  forceContinue: boolean;
  threadStatus?: "idle" | "busy" | "interrupted" | "error";
  selectedDocumentIds: string[];
}) {
  const thread = useStreamContext();
  const { selectedModel } = useThreads();
  const { user } = useAuthContext();
  const meta = thread.getMessagesMetadata(message);
  const parentCheckpoint = meta?.firstSeenState?.parent_checkpoint;

  const [isEditing, setIsEditing] = useState(false);
  const [value, setValue] = useState("");
  const contentString = getContentString(message.content);
  const showContinue =
    isLastHuman &&
    isLastMessageOverall &&
    (threadStatus === "interrupted" || forceContinue);
  const showRetry = isLastHuman && isLastMessageOverall && threadStatus === "error";
  const configurable = useMemo(
    () => ({
      user_id: user?.id || "default",
      query_model: selectedModel,
      response_model: selectedModel,
      selected_document_ids: selectedDocumentIds,
    }),
    [selectedDocumentIds, selectedModel, user?.id],
  );

  const handleSubmitEdit = () => {
    setIsEditing(false);

    const newMessage: Message = { type: "human", content: value };
    thread.submit(
      { messages: [newMessage] },
      {
        checkpoint: parentCheckpoint,
        streamMode: ["messages"],
        optimisticValues: (prev) => {
          const values = meta?.firstSeenState?.values;
          if (!values) return prev;

          return {
            ...values,
            messages: [...(values.messages ?? []), newMessage],
          };
        },
        config: {
          configurable,
        },
      },
    );
  };
  const handleContinue = useCallback(() => {
    thread.submit(
      undefined,
      {
        command: {
          resume: [],
        },
        streamMode: ["messages"],
        config: {
          configurable,
        },
      },
    );
  }, [configurable, thread]);

  const handleRetry = useCallback(() => {
    const newMessage: Message = { type: "human", content: message.content };
    thread.submit(
      { messages: [newMessage] },
      {
        checkpoint: parentCheckpoint,
        streamMode: ["messages"],
        optimisticValues: (prev) => {
          const values = meta?.firstSeenState?.values;
          if (!values) return prev;

          return {
            ...values,
            messages: [...(values.messages ?? []), newMessage],
          };
        },
        config: {
          configurable,
        },
      },
    );
  }, [
    configurable,
    message.content,
    meta?.firstSeenState?.values,
    parentCheckpoint,
    thread,
  ]);

  return (
    <div
      className={cn(
        "group ml-auto flex max-w-[85%] items-start gap-2",
        isEditing && "w-full max-w-xl",
      )}
    >
      <div className={cn("flex flex-col gap-2", isEditing && "w-full")}>
        {isEditing ? (
          <EditableContent
            value={value}
            setValue={setValue}
            onSubmit={handleSubmitEdit}
          />
        ) : (
          <div className="flex flex-col gap-2">
            {Array.isArray(message.content) && message.content.length > 0 && (
              <div className="flex flex-wrap items-end justify-end gap-2">
                {message.content.reduce<React.ReactNode[]>(
                  (acc, block, idx) => {
                    if (isBase64ContentBlock(block)) {
                      acc.push(
                        <MultimodalPreview
                          key={idx}
                          block={block}
                          size="md"
                        />,
                      );
                    }
                    return acc;
                  },
                  [],
                )}
              </div>
            )}
            {contentString ? (
              <div
                className="ml-auto w-fit rounded-2xl px-4 py-2.5 text-right whitespace-pre-wrap leading-relaxed"
                style={{
                  backgroundColor: "var(--chat-user-bubble)",
                  color: "var(--chat-text-primary)",
                  border: "1px solid var(--chat-border)",
                }}
              >
                {contentString}
              </div>
            ) : null}
          </div>
        )}

        <div
          className={cn(
            "ml-auto flex items-center gap-1",
          )}
        >
          <BranchSwitcher
            branch={meta?.branch}
            branchOptions={meta?.branchOptions}
            onSelect={(branch) => thread.setBranch(branch)}
            isLoading={isLoading}
          />
          <CommandBar
            isLoading={isLoading}
            content={contentString}
            isEditing={isEditing}
            setIsEditing={(c) => {
              if (c) {
                setValue(contentString);
              }
              setIsEditing(c);
            }}
            handleSubmitEdit={handleSubmitEdit}
            isHumanMessage={true}
            showContinue={showContinue}
            showRetry={showRetry}
            onContinue={showContinue ? handleContinue : undefined}
            onRetry={showRetry ? handleRetry : undefined}
          />
        </div>
      </div>
    </div>
  );
}

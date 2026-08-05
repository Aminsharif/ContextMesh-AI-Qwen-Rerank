import { AIMessage, ToolMessage } from "@langchain/langgraph-sdk";
import { useEffect, useState, type ReactNode } from "react";
import { motion, AnimatePresence } from "framer-motion";
import {
  BookOpenText,
  ChevronDown,
  ChevronUp,
  File,
  SquareArrowOutUpRight,
} from "lucide-react";
import { cn } from "@/lib/utils";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { TooltipIconButton } from "../tooltip-icon-button";

function isComplexValue(value: any): boolean {
  return Array.isArray(value) || (typeof value === "object" && value !== null);
}

type Document = {
  page_content: string;
  metadata: Record<string, any>;
};

function getUniqueDocuments(documents: Document[]): Document[] {
  return documents.reduce((acc, current) => {
    const exists = acc.find((item) => item.page_content === current.page_content);
    return exists ? acc : acc.concat([current]);
  }, [] as Document[]);
}

function DocumentListItem({ document }: { document: Document }) {
  const description = document.page_content.slice(0, 250);
  return (
    <div
      className="flex w-full flex-col gap-1.5 rounded-lg px-3.5 py-2.5 text-left transition-colors cursor-pointer"
      style={{
        backgroundColor: "var(--chat-surface)",
        border: "1px solid var(--chat-border)",
      }}
    >
      <span
        className="text-sm font-medium line-clamp-1"
        style={{ color: "var(--chat-text-primary)" }}
      >
        {document.metadata?.title ?? "Document"}
      </span>
      <span
        className="text-xs line-clamp-2"
        style={{ color: "var(--chat-text-tertiary)" }}
      >
        {description}
      </span>
    </div>
  );
}

function DocumentDialog({
  document,
  trigger,
}: {
  document: Document;
  trigger?: ReactNode;
}) {
  const dialogTrigger = trigger ? (
    <button
      type="button"
      className="w-full text-left transition-opacity hover:opacity-80"
    >
      {trigger}
    </button>
  ) : (
    <TooltipIconButton
      tooltip={document.metadata?.title ?? "Document"}
      variant="outline"
      className="z-50 h-6 w-6 border-[var(--chat-border)] bg-transparent text-[var(--chat-text-tertiary)] transition-colors hover:bg-[var(--chat-surface-hover)]"
    >
      <File />
    </TooltipIconButton>
  );

  return (
    <Dialog>
      <DialogTrigger asChild>{dialogTrigger}</DialogTrigger>
      <DialogContent
        className="max-h-[80vh] max-w-3xl overflow-y-auto"
        style={{
          backgroundColor: "var(--chat-surface)",
          borderColor: "var(--chat-border-strong)",
          color: "var(--chat-text-primary)",
        }}
      >
        <DialogHeader>
          <DialogTitle className="flex items-center justify-start gap-4">
            <p className="break-words" style={{ color: "var(--chat-text-primary)" }}>
              {document.metadata?.title ?? "Document"}
            </p>
            {document.metadata?.source ? (
              <div className="flex flex-wrap justify-start">
                <a
                  href={document.metadata.source}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center break-all transition-colors duration-200"
                  style={{ color: "var(--chat-accent)" }}
                >
                  Source{" "}
                  <SquareArrowOutUpRight className="ml-1 h-4 w-4 flex-shrink-0" />
                </a>
              </div>
            ) : null}
          </DialogTitle>
        </DialogHeader>
        {document.metadata?.description ? (
          <DialogDescription
            className="break-words whitespace-normal"
            style={{ color: "var(--chat-text-secondary)" }}
          >
            {document.metadata.description}
          </DialogDescription>
        ) : null}
        <hr style={{ borderColor: "var(--chat-border)" }} />
        <div className="mt-2 overflow-hidden">
          <p
            className="whitespace-pre-wrap break-words"
            style={{
              color: "var(--chat-text-primary)",
              overflowWrap: "anywhere",
            }}
          >
            {document.page_content}
          </p>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function stepToProgressFields(step: number): { text: string; isComplete: boolean } {
  switch (step) {
    case 0:
      return { text: "Starting...", isComplete: false };
    case 1:
      return { text: "Generating search query...", isComplete: false };
    case 2:
      return { text: "Retrieving documents...", isComplete: false };
    case 3:
      return { text: "Generating answer...", isComplete: false };
    case 4:
      return { text: "Completed", isComplete: true };
    default:
      return { text: "Processing...", isComplete: false };
  }
}

function ProgressToolCall({ step }: { step: number }) {
  const { text, isComplete } = stepToProgressFields(step);
  if (isComplete) return null;
  return (
    <div className="ml-[-5px] mt-4 flex w-full items-center justify-start gap-3 pb-4 md:max-w-[550px]">
      <div
        className={cn(
          "flex items-center gap-2.5 rounded-2xl px-4 py-2",
          isComplete ? "opacity-60" : "opacity-100",
        )}
        style={{ backgroundColor: "var(--chat-surface)" }}
      >
        <span className="relative flex h-2.5 w-2.5">
          <span
            className={cn(
              "absolute inline-flex h-full w-full rounded-full opacity-60",
              isComplete ? "" : "animate-ping",
            )}
            style={{ backgroundColor: "var(--chat-accent)" }}
          ></span>
          <span
            className="relative inline-flex h-2.5 w-2.5 rounded-full"
            style={{ backgroundColor: "var(--chat-accent)" }}
          ></span>
        </span>
        <span
          className="whitespace-nowrap text-sm font-light"
          style={{ color: "var(--chat-text-secondary)" }}
        >
          {text}
        </span>
        {!isComplete && (
          <span className="ml-1 flex items-center gap-1">
            <span
              className="h-1.5 w-1.5 rounded-full"
              style={{
                backgroundColor: "var(--chat-accent)",
                animation: "chat-pulse 1.4s ease-in-out infinite",
              }}
            ></span>
            <span
              className="h-1.5 w-1.5 rounded-full"
              style={{
                backgroundColor: "var(--chat-accent)",
                animation: "chat-pulse 1.4s ease-in-out 0.2s infinite",
              }}
            ></span>
            <span
              className="h-1.5 w-1.5 rounded-full"
              style={{
                backgroundColor: "var(--chat-accent)",
                animation: "chat-pulse 1.4s ease-in-out 0.4s infinite",
              }}
            ></span>
          </span>
        )}
      </div>
    </div>
  );
}

function PipelineStatusToolCall({
  title,
  steps,
  referenceCount,
}: {
  title: string;
  steps: string[];
  referenceCount: number;
}) {
  const label = title || "Processing";
  const [displayedReferenceCount, setDisplayedReferenceCount] = useState(referenceCount);

  useEffect(() => {
    if (displayedReferenceCount === referenceCount) {
      return;
    }
    const timer = setTimeout(() => {
      setDisplayedReferenceCount((prev) => {
        if (prev === referenceCount) return prev;
        return prev < referenceCount ? prev + 1 : prev - 1;
      });
    }, 100);
    return () => clearTimeout(timer);
  }, [displayedReferenceCount, referenceCount]);

  const currentStep =
    Array.isArray(steps) && steps.length ? steps[steps.length - 1] : "";

  return (
    <div className="overflow-hidden px-1">
      <div className="px-3 py-1">
        <h3 className="font-medium" style={{ color: "var(--chat-text-primary)" }}>
          {label}
        </h3>
      </div>
      {currentStep ? (
        <div className="px-3 py-2">
          {(() => {
            const baseStepText = currentStep.replace(/^\d+\.\s*/, "").trim();
            const lowerStepText = baseStepText.toLowerCase();
            const isRetrieveStep =
              lowerStepText.includes("retrieve documents") ||
              lowerStepText.includes("retrieving documents");
            const stepText = isRetrieveStep
              ? baseStepText.match(/\(\s*\d+\s*found\s*\)/i)
                ? baseStepText.replace(
                  /\(\s*\d+\s*found\s*\)/gi,
                  `(${displayedReferenceCount} found )`,
                )
                : `${baseStepText} (${displayedReferenceCount} found )`
              : baseStepText;
            return (
              <div className="flex items-start gap-2 whitespace-pre-wrap text-sm">
                <span className="relative mt-1 inline-flex h-2.5 w-2.5 flex-shrink-0">
                  <span
                    className="absolute inline-flex h-full w-full animate-ping rounded-full opacity-60"
                    style={{ backgroundColor: "var(--chat-accent)" }}
                  />
                  <span
                    className="relative inline-flex h-2.5 w-2.5 rounded-full"
                    style={{ backgroundColor: "var(--chat-accent)" }}
                  />
                </span>
                <span className="leading-5" style={{ color: "var(--chat-text-primary)" }}>
                  {stepText}
                </span>
              </div>
            );
          })()}
        </div>
      ) : null}
    </div>
  );
}

function SelectedDocumentsToolCall({ documents }: { documents: Document[] }) {
  if (!documents.length) return null;

  const uniqueDocuments = getUniqueDocuments(documents);
  const referenceCount = uniqueDocuments.length;
  const referenceLabel =
    referenceCount === 1 ? "1 reference" : `${referenceCount} references`;

  return (
    <div className="mb-1 flex flex-col">
      <Sheet>
        <SheetTrigger asChild>
          <button
            type="button"
            className="inline-flex w-fit items-center gap-2 rounded-full px-4 py-2 text-sm shadow-sm transition-colors"
            style={{
              backgroundColor: "var(--chat-surface)",
              border: "1px solid var(--chat-border)",
              color: "var(--chat-text-primary)",
            }}
          >
            <BookOpenText className="h-4 w-4" style={{ color: "var(--chat-accent)" }} />
            <span className="font-medium">{referenceLabel}</span>
          </button>
        </SheetTrigger>
        <SheetContent
          side="right"
          className="chat-scrollbar flex-grow overflow-y-auto md:min-w-[50vw] min-w-[70vw]"
          style={{
            backgroundColor: "var(--chat-main)",
            borderColor: "var(--chat-border)",
          }}
        >
          <SheetHeader>
            <SheetTitle style={{ color: "var(--chat-text-primary)" }}>
              View all references
            </SheetTitle>
          </SheetHeader>
          <div className="flex flex-col gap-2 px-4 pb-4 pt-4">
            {uniqueDocuments.map((document, docIndex) => (
              <DocumentDialog
                key={`all-documents-${docIndex}`}
                document={document}
                trigger={<DocumentListItem document={document} />}
              />
            ))}
          </div>
        </SheetContent>
      </Sheet>
    </div>
  );
}

export function ToolCalls({
  toolCalls,
}: {
  toolCalls: AIMessage["tool_calls"];
}) {
  if (!toolCalls || toolCalls.length === 0) return null;
  const selectedDocuments = toolCalls.flatMap((tc) => {
    if (tc.name !== "selected_documents") return [];
    const args = tc.args as Record<string, any>;
    return Array.isArray(args?.documents) ? (args.documents as Document[]) : [];
  });
  const uniqueSelectedDocuments = getUniqueDocuments(selectedDocuments);
  const toolCallsWithoutSelected = toolCalls.filter(
    (tc) => tc.name !== "selected_documents",
  );
  const visibleToolCalls = toolCallsWithoutSelected.filter((tc) => {
    if (tc.name === "progress" || tc.name === "pipeline_status") {
      return true;
    }
    const name = String(tc.name ?? "").toLowerCase();
    if (
      name === "grade" ||
      name === "gradedocuments" ||
      name.includes("score") ||
      name.includes("rerank") ||
      name.includes("rank") ||
      name === "route" ||
      name === "generate_queries" ||
      name === "generate_query" ||
      name === "retrieve" ||
      name === "rerank" ||
      name === "generate" ||
      name === "chat" ||
      name === "fallback"
    ) {
      return false;
    }
    const args = tc.args as Record<string, any>;
    const hasScoreData =
      !!args &&
      (Object.prototype.hasOwnProperty.call(args, "score") ||
        Object.prototype.hasOwnProperty.call(args, "scores") ||
        Object.prototype.hasOwnProperty.call(args, "binary_score") ||
        Object.prototype.hasOwnProperty.call(args, "reason"));
    if (hasScoreData) {
      return false;
    }
    const hasArgs = args && Object.keys(args).length > 0;
    return hasArgs;
  });

  return (
    <div className="mr-auto grid w-full max-w-3xl grid-rows-[1fr_auto] gap-2">
      {visibleToolCalls.map((tc, idx) => {
        const args = tc.args as Record<string, any>;
        const hasArgs = Object.keys(args).length > 0;
        if (tc.name === "generating_questions") {
          return null;
        }
        if (tc.name === "progress") {
          return (
            <ProgressToolCall
              key={tc.id ?? idx}
              step={typeof args?.step === "number" ? args.step : 0}
            />
          );
        }
        if (tc.name === "pipeline_status") {
          return (
            <PipelineStatusToolCall
              key={tc.id ?? idx}
              title={typeof args?.title === "string" ? args.title : "Processing"}
              steps={Array.isArray(args?.steps) ? args.steps : []}
              referenceCount={
                typeof args?.referenceCount === "number"
                  ? args.referenceCount
                  : uniqueSelectedDocuments.length
              }
            />
          );
        }
        return (
          <div
            key={idx}
            className="overflow-hidden rounded-lg"
            style={{
              border: "1px solid var(--chat-border)",
            }}
          >
            <div
              className="px-4 py-2"
              style={{
                backgroundColor: "var(--chat-surface)",
                borderBottom: "1px solid var(--chat-border)",
              }}
            >
              <h3 className="font-medium" style={{ color: "var(--chat-text-primary)" }}>
                {tc.name}
                {tc.id && (
                  <code
                    className="ml-2 rounded px-2 py-1 text-sm"
                    style={{
                      backgroundColor: "var(--chat-surface-hover)",
                      color: "var(--chat-text-secondary)",
                    }}
                  >
                    {tc.id}
                  </code>
                )}
              </h3>
            </div>
            {hasArgs ? (
              <table className="min-w-full">
                <tbody>
                  {Object.entries(args).map(([key, value], argIdx) => (
                    <tr
                      key={argIdx}
                      style={{
                        borderBottom: "1px solid var(--chat-border)",
                      }}
                    >
                      <td
                        className="px-4 py-2 text-sm font-medium whitespace-nowrap"
                        style={{ color: "var(--chat-text-primary)" }}
                      >
                        {key}
                      </td>
                      <td
                        className="px-4 py-2 text-sm"
                        style={{ color: "var(--chat-text-secondary)" }}
                      >
                        {isComplexValue(value) ? (
                          <code
                            className="rounded px-2 py-1 font-mono text-sm break-all"
                            style={{
                              backgroundColor: "var(--chat-surface)",
                            }}
                          >
                            {JSON.stringify(value, null, 2)}
                          </code>
                        ) : (
                          String(value)
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <code
                className="block p-3 text-sm"
                style={{ color: "var(--chat-text-tertiary)" }}
              >
                {"{}"}
              </code>
            )}
          </div>
        );
      })}
      <SelectedDocumentsToolCall documents={uniqueSelectedDocuments} />
    </div>
  );
}

export function ToolResult({ message }: { message: ToolMessage }) {
  const [isExpanded, setIsExpanded] = useState(false);

  let parsedContent: any;
  let isJsonContent = false;

  try {
    if (typeof message.content === "string") {
      parsedContent = JSON.parse(message.content);
      isJsonContent = isComplexValue(parsedContent);
    }
  } catch {
    // Content is not JSON, use as is
    parsedContent = message.content;
  }

  const contentStr = isJsonContent
    ? JSON.stringify(parsedContent, null, 2)
    : String(message.content);
  const contentLines = contentStr.split("\n");
  const shouldTruncate = contentLines.length > 4 || contentStr.length > 500;
  const displayedContent =
    shouldTruncate && !isExpanded
      ? contentStr.length > 500
        ? contentStr.slice(0, 500) + "..."
        : contentLines.slice(0, 4).join("\n") + "\n..."
      : contentStr;

  return (
    <div className="mx-auto grid max-w-3xl grid-rows-[1fr_auto] gap-2">
      <div
        className="overflow-hidden rounded-lg"
        style={{ border: "1px solid var(--chat-border)" }}
      >
        <div
          className="px-4 py-2"
          style={{
            backgroundColor: "var(--chat-surface)",
            borderBottom: "1px solid var(--chat-border)",
          }}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            {message.name ? (
              <h3 className="font-medium" style={{ color: "var(--chat-text-primary)" }}>
                Tool Result:{" "}
                <code
                  className="rounded px-2 py-1"
                  style={{
                    backgroundColor: "var(--chat-surface-hover)",
                    color: "var(--chat-text-secondary)",
                  }}
                >
                  {message.name}
                </code>
              </h3>
            ) : (
              <h3 className="font-medium" style={{ color: "var(--chat-text-primary)" }}>
                Tool Result
              </h3>
            )}
            {message.tool_call_id && (
              <code
                className="ml-2 rounded px-2 py-1 text-sm"
                style={{
                  backgroundColor: "var(--chat-surface-hover)",
                  color: "var(--chat-text-tertiary)",
                }}
              >
                {message.tool_call_id}
              </code>
            )}
          </div>
        </div>
        <motion.div
          style={{ backgroundColor: "var(--chat-surface)" }}
          className="min-w-full"
          initial={false}
          animate={{ height: "auto" }}
          transition={{ duration: 0.3 }}
        >
          <div className="p-3">
            <AnimatePresence
              mode="wait"
              initial={false}
            >
              <motion.div
                key={isExpanded ? "expanded" : "collapsed"}
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -20 }}
                transition={{ duration: 0.2 }}
              >
                {isJsonContent ? (
                  <table className="min-w-full">
                    <tbody>
                      {(Array.isArray(parsedContent)
                        ? isExpanded
                          ? parsedContent
                          : parsedContent.slice(0, 5)
                        : Object.entries(parsedContent)
                      ).map((item, argIdx) => {
                        const [key, value] = Array.isArray(parsedContent)
                          ? [argIdx, item]
                          : [item[0], item[1]];
                        return (
                          <tr
                            key={argIdx}
                            style={{
                              borderBottom: "1px solid var(--chat-border)",
                            }}
                          >
                            <td
                              className="px-4 py-2 text-sm font-medium whitespace-nowrap"
                              style={{ color: "var(--chat-text-primary)" }}
                            >
                              {key}
                            </td>
                            <td
                              className="px-4 py-2 text-sm"
                              style={{ color: "var(--chat-text-secondary)" }}
                            >
                              {isComplexValue(value) ? (
                                <code
                                  className="rounded px-2 py-1 font-mono text-sm break-all"
                                  style={{
                                    backgroundColor: "var(--chat-surface-hover)",
                                  }}
                                >
                                  {JSON.stringify(value, null, 2)}
                                </code>
                              ) : (
                                String(value)
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                ) : (
                  <code
                    className="block text-sm"
                    style={{ color: "var(--chat-text-secondary)" }}
                  >
                    {displayedContent}
                  </code>
                )}
              </motion.div>
            </AnimatePresence>
          </div>
          {((shouldTruncate && !isJsonContent) ||
            (isJsonContent &&
              Array.isArray(parsedContent) &&
              parsedContent.length > 5)) && (
              <motion.button
                onClick={() => setIsExpanded(!isExpanded)}
                className="flex w-full cursor-pointer items-center justify-center py-2 transition-all duration-200"
                style={{
                  borderTop: "1px solid var(--chat-border)",
                  color: "var(--chat-text-tertiary)",
                }}
                initial={{ scale: 1 }}
                whileHover={{ scale: 1.02 }}
                whileTap={{ scale: 0.98 }}
              >
                {isExpanded ? <ChevronUp /> : <ChevronDown />}
              </motion.button>
            )}
        </motion.div>
      </div>
    </div>
  );
}

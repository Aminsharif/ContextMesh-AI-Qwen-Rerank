import React from "react";
import { useThreads } from "../providers/Thread";
import { ModelOptions } from "../app/types";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "./ui/select";

const modelOptionsAndLabels: Partial<Record<ModelOptions, string>> = {
  "groq/llama-3.1-8b-instant": "llama-3.1-8b-instant",
  "groq/llama-3.3-70b-versatile": "llama-3.3-70b",
  "groq/qwen/qwen3-32b": "qwen3-32b",
  "groq/meta-llama/llama-4-scout-17b-16e-instruct": "llama-4-scout-17b"
};

export function SelectModelComponent() {
  const { selectedModel, setSelectedModel } = useThreads();
  
  return (
    <Select
      onValueChange={(v) => setSelectedModel(v as ModelOptions)}
      value={selectedModel}
      defaultValue="groq/llama-3.3-70b-versatile"
    >
      <SelectTrigger
        className="h-8 w-[160px] gap-1.5 rounded-lg border-[var(--chat-border)] bg-[var(--chat-surface)] text-xs font-medium text-[var(--chat-text-secondary)] transition-colors hover:bg-[var(--chat-surface-hover)] focus:ring-1 focus:ring-[var(--chat-accent)] sm:h-9 sm:w-[180px] sm:text-sm"
      >
        <SelectValue placeholder="Select Model" />
      </SelectTrigger>
      <SelectContent
        className="rounded-lg border-[var(--chat-border-strong)] bg-[var(--chat-surface)] text-[var(--chat-text-primary)] shadow-xl"
      >
        {Object.entries(modelOptionsAndLabels).map(([model, label]) => (
          <SelectItem 
            className="cursor-pointer rounded-md text-sm text-[var(--chat-text-secondary)] transition-colors hover:bg-[var(--chat-surface-hover)] hover:text-[var(--chat-text-primary)] focus:bg-[var(--chat-surface-hover)] focus:text-[var(--chat-text-primary)]" 
            key={model} 
            value={model}
          >
            {label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

export const SelectModel = React.memo(SelectModelComponent);
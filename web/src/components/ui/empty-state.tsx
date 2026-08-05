import React from "react";
import { FolderSearch } from "lucide-react";

interface EmptyStateProps {
  title: string;
  description: string;
  icon?: React.ElementType;
  action?: React.ReactNode;
}

export function EmptyState({ title, description, icon, action }: EmptyStateProps) {
  const Icon = icon || FolderSearch;
  
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-[var(--chat-border)] bg-[var(--chat-surface)] px-6 py-12 text-center shadow-sm">
      <div className="flex h-12 w-12 items-center justify-center rounded-full bg-[var(--chat-surface-hover)]">
        <Icon className="h-6 w-6 text-[var(--chat-text-tertiary)]" />
      </div>
      <h3 className="mt-4 text-sm font-semibold text-[var(--chat-text-primary)]">{title}</h3>
      <p className="mt-2 text-sm text-[var(--chat-text-tertiary)] max-w-sm">
        {description}
      </p>
      {action && <div className="mt-6">{action}</div>}
    </div>
  );
}

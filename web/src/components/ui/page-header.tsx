import React from "react";

interface PageHeaderProps {
  heading: string;
  description?: string;
  subheading?: string;
  children?: React.ReactNode;
}

export function PageHeader({ heading, description, subheading, children }: PageHeaderProps) {
  return (
    <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between pb-2">
      <div className="space-y-1">
        {subheading && (
          <p className="text-sm font-medium text-[var(--chat-accent)] uppercase tracking-wider">
            {subheading}
          </p>
        )}
        <h1 className="text-2xl font-bold tracking-tight text-[var(--chat-text-primary)]">
          {heading}
        </h1>
        {description && (
          <p className="text-sm text-[var(--chat-text-tertiary)] max-w-2xl">
            {description}
          </p>
        )}
      </div>
      {children && <div className="flex items-center gap-3">{children}</div>}
    </div>
  );
}

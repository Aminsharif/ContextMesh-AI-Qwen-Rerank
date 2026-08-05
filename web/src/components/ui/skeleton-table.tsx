import React from "react";

interface SkeletonTableProps {
  rows?: number;
  columns?: number;
}

export function SkeletonTable({ rows = 5, columns = 4 }: SkeletonTableProps) {
  return (
    <div className="w-full overflow-auto rounded-2xl border border-[var(--chat-border)] bg-[var(--chat-surface)] shadow-sm">
      <table className="w-full text-sm text-left">
        <thead className="bg-[var(--chat-surface-hover)] border-b border-[var(--chat-border)]">
          <tr>
            {Array.from({ length: columns }).map((_, i) => (
              <th key={i} className="px-4 py-4">
                <div className="h-4 w-24 rounded bg-[var(--chat-border-strong)] animate-pulse" />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {Array.from({ length: rows }).map((_, rowIndex) => (
            <tr key={rowIndex} className="border-b border-[var(--chat-border)] last:border-0">
              {Array.from({ length: columns }).map((_, colIndex) => (
                <td key={colIndex} className="px-4 py-4">
                  <div 
                    className="h-4 rounded bg-[var(--chat-surface-hover)] animate-pulse" 
                    style={{ width: `${Math.floor(Math.random() * (90 - 40 + 1) + 40)}%` }}
                  />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

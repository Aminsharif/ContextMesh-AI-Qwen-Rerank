"use client";

import { ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Input } from "@/components/ui/input";
import { Search } from "lucide-react";
import { cn } from "@/lib/utils";
import { ThemeToggle } from "@/components/ThemeToggle";

export function Topbar({
  showActions = true,
  variant = "full",
  leftSlot,
}: {
  showActions?: boolean;
  variant?: "full" | "contained";
  leftSlot?: ReactNode;
}) {
  const pathname = usePathname();

  return (
    <div
      className="sticky top-0 z-20"
      style={{
        backgroundColor: "var(--chat-main)",
        borderBottom: "1px solid var(--chat-border)",
      }}
    >
      <div
        className={cn(
          "flex h-14 items-center justify-between",
          variant === "contained"
            ? "mx-auto max-w-7xl px-3 sm:px-4 lg:px-6"
            : "px-3 sm:px-4 lg:px-8",
        )}
      >
        {/* Left: mobile menu + breadcrumbs */}
        <div className="flex min-w-0 items-center gap-2">
          {leftSlot}
          <div className="flex min-w-0 items-center gap-1 overflow-x-auto">
            {[
              { label: "Chat", href: "/" },
              { label: "Ingestion", href: "/ingestion" },
              { label: "Admin", href: "/admin" },
            ].map((item) => {
              const isActive =
                item.href === "/"
                  ? pathname === "/"
                  : pathname.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={cn(
                    "shrink-0 rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors sm:text-sm",
                    isActive
                      ? "text-[var(--chat-accent)] bg-[var(--chat-accent-soft)]"
                      : "text-[var(--chat-text-secondary)] hover:bg-[var(--chat-surface-hover)] hover:text-[var(--chat-text-primary)]",
                  )}
                >
                  {item.label}
                </Link>
              );
            })}
          </div>
        </div>

        {/* Right: search + theme toggle */}
        <div className="flex items-center gap-2">
          {showActions && (
            <div
              className="hidden items-center gap-2 rounded-lg px-3 py-2 text-sm md:flex"
              style={{
                backgroundColor: "var(--chat-surface)",
                border: "1px solid var(--chat-border)",
              }}
            >
              <Search className="size-4" style={{ color: "var(--chat-text-tertiary)" }} />
              <Input
                placeholder="Search admin..."
                className="h-auto border-none bg-transparent p-0 text-sm shadow-none focus-visible:ring-0"
                style={{ color: "var(--chat-text-primary)" }}
              />
            </div>
          )}
          <ThemeToggle />
        </div>
      </div>
    </div>
  );
}

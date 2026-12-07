"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  BarChart3,
  ClipboardCheck,
  FileText,
  Gauge,
  GitBranch,
  LayoutDashboard,
  Layers,
  Radar,
  ShieldCheck,
  Settings,
  Shield,
  Users,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { ThemeToggle } from "@/components/ThemeToggle";

export const adminNavItems = [
  { label: "Dashboard", href: "/admin", icon: LayoutDashboard },
  { label: "Users", href: "/admin/users", icon: Users },
  { label: "LLM Providers", href: "/admin/providers", icon: Shield },
  { label: "LLM Models", href: "/admin/models", icon: Layers },
  { label: "Documents", href: "/admin/documents", icon: GitBranch },
  { label: "Retrieval Eval", href: "/admin/retrieval-evaluation", icon: ClipboardCheck },
  { label: "Retrieval Capacity", href: "/admin/retrieval-capacity", icon: Gauge },
  { label: "Reliability", href: "/admin/retrieval-reliability", icon: Radar },
  { label: "Release Readiness", href: "/admin/release-readiness", icon: ShieldCheck },
  { label: "Vector Stores", href: "/admin/vector-stores", icon: Activity },
  { label: "Usage Analytics", href: "/admin/usage", icon: BarChart3 },
  { label: "Retrieval Logs", href: "/admin/logs", icon: FileText },
  { label: "Settings", href: "/admin/settings", icon: Settings },
];

export function SidebarNav({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();

  return (
    <nav className="flex flex-1 flex-col gap-0.5 overflow-y-auto px-3 pb-6 pt-2">
      {adminNavItems.map((item) => {
        const isActive =
          item.href === "/admin"
            ? pathname === "/admin"
            : pathname.startsWith(item.href);
        return (
          <Link
            key={item.href}
            href={item.href}
            onClick={onNavigate}
            className={cn(
              "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
              isActive
                ? "text-[var(--chat-accent)] bg-[var(--chat-accent-soft)]"
                : "text-[var(--chat-text-secondary)] hover:bg-[var(--chat-surface-hover)] hover:text-[var(--chat-text-primary)]",
            )}
          >
            <item.icon className="size-4 flex-shrink-0" />
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}

export function Sidebar() {
  return (
    <aside
      className="hidden h-screen w-64 flex-col md:flex"
      style={{
        backgroundColor: "var(--chat-sidebar)",
        borderRight: "1px solid var(--chat-border)",
      }}
    >
      {/* Header */}
      <div
        className="flex h-14 items-center justify-between px-4"
        style={{ borderBottom: "1px solid var(--chat-border)" }}
      >
        <Link
          href="/admin"
          className="text-sm font-semibold"
          style={{ color: "var(--chat-text-primary)" }}
        >
          Admin Console
        </Link>
        <ThemeToggle />
      </div>

      {/* Nav */}
      <SidebarNav />

      {/* Footer health pill */}
      <div className="px-3 pb-4">
        <div
          className="rounded-lg px-3 py-2.5 text-xs"
          style={{
            backgroundColor: "var(--chat-surface)",
            border: "1px solid var(--chat-border)",
            color: "var(--chat-text-tertiary)",
          }}
        >
          System Health:{" "}
          <span className="font-medium text-emerald-500">Healthy</span>
        </div>
      </div>
    </aside>
  );
}

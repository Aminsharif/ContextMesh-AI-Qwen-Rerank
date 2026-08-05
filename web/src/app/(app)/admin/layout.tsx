"use client";

import { useState } from "react";
import { usePathname } from "next/navigation";
import { motion, AnimatePresence } from "framer-motion";
import { Menu } from "lucide-react";
import { Sidebar, SidebarNav } from "@/components/admin/Sidebar";
import { Topbar } from "@/components/admin/Topbar";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";

export default function AdminLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const pathname = usePathname();

  return (
    <div
      className="flex h-screen"
      style={{ backgroundColor: "var(--chat-main)" }}
    >
      <Sidebar />
      <div className="flex flex-1 flex-col overflow-hidden">
        <Topbar
          showActions={false}
          leftSlot={
            <Sheet open={mobileNavOpen} onOpenChange={setMobileNavOpen}>
              <SheetTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-8 w-8 md:hidden"
                  style={{ color: "var(--chat-text-secondary)" }}
                  aria-label="Open admin menu"
                >
                  <Menu className="size-4" />
                </Button>
              </SheetTrigger>
              <SheetContent
                side="left"
                className="w-[85vw] max-w-[320px] p-0"
                style={{
                  backgroundColor: "var(--chat-sidebar)",
                  borderColor: "var(--chat-border)",
                }}
              >
                <SheetHeader
                  className="px-4 py-3 text-left"
                  style={{ borderBottom: "1px solid var(--chat-border)" }}
                >
                  <SheetTitle
                    className="text-sm font-semibold"
                    style={{ color: "var(--chat-text-primary)" }}
                  >
                    Admin Console
                  </SheetTitle>
                </SheetHeader>
                <div className="flex h-full min-h-0 flex-col">
                  <SidebarNav onNavigate={() => setMobileNavOpen(false)} />
                  <div className="px-3 pb-6">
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
                </div>
              </SheetContent>
            </Sheet>
          }
        />
        <main
          className="chat-scrollbar flex-1 overflow-y-auto p-4 md:p-8 relative"
          style={{ backgroundColor: "var(--chat-main)" }}
        >
          <AnimatePresence mode="wait">
            <motion.div
              key={pathname}
              initial={{ opacity: 0, y: 15 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -15 }}
              transition={{ duration: 0.3, ease: "easeOut" }}
              className="h-full"
            >
              {children}
            </motion.div>
          </AnimatePresence>
        </main>
      </div>
    </div>
  );
}

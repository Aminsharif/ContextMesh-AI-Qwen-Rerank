import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useMemo } from "react";

type UserRow = {
  id: string;
  name: string;
  email: string;
  role: string;
  status: string;
  usage: string;
};

type UsageSummary = {
  user_id: string;
  api_calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  total_cost: number;
};

interface UserUsageModalProps {
  user: UserRow | null;
  summary: UsageSummary | null;
  isLoading: boolean;
  onOpenChange: (open: boolean) => void;
}

export function UserUsageModal({ user, summary, isLoading, onOpenChange }: UserUsageModalProps) {
  const numberFormatter = useMemo(() => new Intl.NumberFormat("en-US"), []);
  const currencyFormatter = useMemo(
    () =>
      new Intl.NumberFormat("en-US", {
        style: "currency",
        currency: "USD",
        minimumFractionDigits: 6,
        maximumFractionDigits: 6,
      }),
    []
  );

  return (
    <Dialog open={Boolean(user)} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md bg-[var(--chat-surface)] border-[var(--chat-border)]">
        <DialogHeader>
          <DialogTitle className="text-[var(--chat-text-primary)]">User Usage</DialogTitle>
          <DialogDescription className="text-[var(--chat-text-tertiary)]">
            Usage details for {user?.name ?? "user"}.
          </DialogDescription>
        </DialogHeader>
        {user ? (
          <div className="space-y-4 text-sm mt-2">
            <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between p-3 rounded-lg bg-[var(--chat-surface-hover)] border border-[var(--chat-border)]">
              <span className="text-[var(--chat-text-secondary)]">Token Usage</span>
              <div className="text-right">
                <div className="font-semibold text-[var(--chat-text-primary)]">
                    {isLoading ? "Loading..." : numberFormatter.format(summary?.total_tokens ?? 0)} total
                </div>
                {!isLoading && (
                    <div className="text-xs text-[var(--chat-text-tertiary)]">
                        {numberFormatter.format(summary?.prompt_tokens ?? 0)} prompt · {numberFormatter.format(summary?.completion_tokens ?? 0)} completion
                    </div>
                )}
              </div>
            </div>
            
            <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between p-3 rounded-lg bg-[var(--chat-surface-hover)] border border-[var(--chat-border)]">
              <span className="text-[var(--chat-text-secondary)]">API Cost</span>
              <div className="text-right">
                <div className="font-semibold text-[var(--chat-text-primary)]">
                    {isLoading ? "Loading..." : currencyFormatter.format(summary?.total_cost ?? 0)}
                </div>
                {!isLoading && (
                    <div className="text-xs text-[var(--chat-text-tertiary)]">
                        {numberFormatter.format(summary?.api_calls ?? 0)} calls
                    </div>
                )}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3 pt-2">
                 <div className="p-3 rounded-lg border border-[var(--chat-border)] bg-[var(--chat-main)]">
                     <div className="text-xs text-[var(--chat-text-tertiary)] mb-1">Role</div>
                     <div className="text-sm font-medium text-[var(--chat-text-secondary)]">{user.role}</div>
                 </div>
                 <div className="p-3 rounded-lg border border-[var(--chat-border)] bg-[var(--chat-main)]">
                     <div className="text-xs text-[var(--chat-text-tertiary)] mb-1">Status</div>
                     <div className="text-sm font-medium text-[var(--chat-text-secondary)]">{user.status}</div>
                 </div>
            </div>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

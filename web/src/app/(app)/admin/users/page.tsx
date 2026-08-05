"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { UsersTable } from "@/components/admin/UsersTable";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmationDialog } from "@/components/ui/confirmation-dialog";
import { adminUsersApi, llmUsageApi } from "@/lib/api";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { toast } from "sonner";
import { PageHeader } from "@/components/ui/page-header";
import { UserUsageModal } from "@/components/admin/users/UserUsageModal";
import { ResetPasswordModal } from "@/components/admin/users/ResetPasswordModal";
import { Search, RefreshCw } from "lucide-react";

type ApiUser = {
  id: string;
  email?: string | null;
  full_name?: string | null;
  role?: string | null;
  is_active?: boolean | null;
  credits_available?: number | null;
};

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

export default function UsersPage() {
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [role, setRole] = useState("all");
  const [status, setStatus] = useState("all");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [users, setUsers] = useState<ApiUser[]>([]);
  const [total, setTotal] = useState(0);
  const [isLoading, setIsLoading] = useState(false);
  
  // Modal States
  const [usageUser, setUsageUser] = useState<UserRow | null>(null);
  const [usageSummary, setUsageSummary] = useState<UsageSummary | null>(null);
  const [usageLoading, setUsageLoading] = useState(false);
  
  const [passwordUser, setPasswordUser] = useState<UserRow | null>(null);
  const [passwordValues, setPasswordValues] = useState({
    newPassword: "",
    confirmPassword: "",
  });
  const [passwordErrors, setPasswordErrors] = useState<{
    newPassword?: string;
    confirmPassword?: string;
  }>({});
  
  const [statusTarget, setStatusTarget] = useState<{
    user: UserRow;
    isActive: boolean;
  } | null>(null);
  const [deleteUser, setDeleteUser] = useState<UserRow | null>(null);
  const [actionLoading, setActionLoading] = useState(false);

  // Debounced search
  useEffect(() => {
    const handle = window.setTimeout(() => {
      setSearch(searchInput);
    }, 300);
    return () => window.clearTimeout(handle);
  }, [searchInput]);

  useEffect(() => {
    setPage(1);
  }, [search, role, status, pageSize]);

  // Data Loading
  const fetchUsers = useCallback(async () => {
    const payload = await adminUsersApi.list({
      limit: pageSize,
      offset: (page - 1) * pageSize,
      search: search.trim() || undefined,
      role: role !== "all" ? role : undefined,
      status: status !== "all" ? status : undefined,
    });
    const items = Array.isArray(payload.data) ? payload.data : [];
    const meta = payload.meta as { total?: number } | undefined;
    const totalValue =
      typeof meta?.total === "number" ? meta.total : items.length;
    return { items, totalValue };
  }, [page, pageSize, role, search, status]);

  const reloadUsers = useCallback(async () => {
    setIsLoading(true);
    try {
      const result = await fetchUsers();
      setUsers(result.items);
      setTotal(result.totalValue);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to fetch users.");
    } finally {
      setIsLoading(false);
    }
  }, [fetchUsers]);

  useEffect(() => {
    reloadUsers();
  }, [reloadUsers]);

  const tableRows = useMemo<UserRow[]>(() => {
    const formatStatus = (value?: boolean | null) => {
      if (value === true) return "Active";
      if (value === false) return "Inactive";
      return "Unknown";
    };
    const formatRole = (value?: string | null) => {
      if (!value) return "Member";
      return value.charAt(0).toUpperCase() + value.slice(1);
    };
    return users.map((user) => {
      const email = user.email ?? "";
      const name =
        user.full_name?.trim() ||
        (email ? email.split("@")[0] : "Unknown");
      return {
        id: user.id,
        name,
        email: email || "—",
        role: formatRole(user.role),
        status: formatStatus(user.is_active),
        usage:
          typeof user.credits_available === "number"
            ? `${user.credits_available} credits`
            : "—",
      };
    });
  }, [users]);

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  useEffect(() => {
    if (page > totalPages) setPage(Math.max(1, totalPages));
  }, [page, totalPages]);

  // Fetch Usage Info Layer
  useEffect(() => {
    if (!usageUser) {
      setUsageSummary(null);
      setUsageLoading(false);
      return;
    }
    let isActive = true;
    const loadUsageSummary = async () => {
      setUsageLoading(true);
      try {
        const data = await llmUsageApi.userSummary(usageUser.id);
        if (!isActive) return;
        setUsageSummary({
          user_id: String(data.user_id ?? usageUser.id),
          api_calls: Number(data.api_calls ?? 0),
          prompt_tokens: Number(data.prompt_tokens ?? 0),
          completion_tokens: Number(data.completion_tokens ?? 0),
          total_tokens: Number(data.total_tokens ?? 0),
          total_cost: Number(data.total_cost ?? 0),
        });
      } catch (error) {
        if (!isActive) return;
        toast.error(
          error instanceof Error ? error.message : "Failed to load user usage summary.",
        );
      } finally {
        if (isActive) setUsageLoading(false);
      }
    };
    loadUsageSummary();
    return () => { isActive = false; };
  }, [usageUser]);

  // Action Handlers
  const validatePasswordForm = () => {
    const nextErrors: { newPassword?: string; confirmPassword?: string } = {};
    if (!passwordValues.newPassword) {
      nextErrors.newPassword = "New password is required.";
    } else {
      if (passwordValues.newPassword.length < 8) {
        nextErrors.newPassword = "Password must be at least 8 characters.";
      } else if (!/[A-Z]/.test(passwordValues.newPassword)) {
        nextErrors.newPassword = "Password must contain at least one uppercase letter.";
      } else if (!/[a-z]/.test(passwordValues.newPassword)) {
        nextErrors.newPassword = "Password must contain at least one lowercase letter.";
      } else if (!/[0-9]/.test(passwordValues.newPassword)) {
        nextErrors.newPassword = "Password must contain at least one number.";
      }
    }
    if (passwordValues.confirmPassword !== passwordValues.newPassword) {
      nextErrors.confirmPassword = "Passwords do not match.";
    }
    setPasswordErrors(nextErrors);
    return Object.keys(nextErrors).length === 0;
  };

  const handleUpdateStatus = async () => {
    if (!statusTarget || actionLoading) return;
    setActionLoading(true);
    try {
      await adminUsersApi.updateStatus(statusTarget.user.id, statusTarget.isActive);
      toast.success(
        statusTarget.isActive ? "User set to active." : "User set to inactive.",
      );
      setStatusTarget(null);
      await reloadUsers();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to update user status.");
    } finally {
      setActionLoading(false);
    }
  };

  const handleDeleteUser = async () => {
    if (!deleteUser || actionLoading) return;
    setActionLoading(true);
    try {
      await adminUsersApi.delete(deleteUser.id);
      toast.success("User deleted.");
      setDeleteUser(null);
      await reloadUsers();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to delete user.");
    } finally {
      setActionLoading(false);
    }
  };

  const handleResetPassword = async () => {
    if (!passwordUser || actionLoading) return;
    if (!validatePasswordForm()) return;
    setActionLoading(true);
    try {
      await adminUsersApi.resetPassword(passwordUser.id, passwordValues.newPassword);
      toast.success("Password updated.");
      setPasswordUser(null);
      setPasswordValues({ newPassword: "", confirmPassword: "" });
      setPasswordErrors({});
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to reset password.");
    } finally {
      setActionLoading(false);
    }
  };

  return (
    <div className="space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      <PageHeader 
        heading="Users Management" 
        subheading="Users"
        description="Manage system users, their roles, authentication status, and view aggregate usage metrics."
      >
        <Button variant="outline" size="sm" onClick={reloadUsers} disabled={isLoading} className="gap-2">
            <RefreshCw className={`h-4 w-4 ${isLoading ? "animate-spin" : ""}`} />
            Refresh
        </Button>
      </PageHeader>

      <Card className="rounded-2xl border-[var(--chat-border)] bg-[var(--chat-surface)] shadow-none">
        <CardContent className="space-y-6 p-4 sm:p-6">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-center xl:justify-between">
            <div className="relative w-full lg:max-w-sm">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-[var(--chat-text-tertiary)]" />
                <Input
                    placeholder="Search users by name or email..."
                    value={searchInput}
                    onChange={(e) => setSearchInput(e.target.value)}
                    className="pl-9 bg-[var(--chat-surface-hover)] border-transparent focus-visible:ring-1 focus-visible:ring-[var(--chat-accent)] transition-all"
                />
            </div>
            <div className="flex gap-2">
              <Select value={role} onValueChange={setRole}>
                <SelectTrigger className="w-full sm:w-[160px] bg-[var(--chat-main)] border-[var(--chat-border)]">
                  <SelectValue placeholder="Role" />
                </SelectTrigger>
                <SelectContent className="bg-[var(--chat-surface)] border-[var(--chat-border)] text-[var(--chat-text-primary)]">
                  <SelectItem value="all">All Roles</SelectItem>
                  <SelectItem value="admin">Admin</SelectItem>
                  <SelectItem value="user">User</SelectItem>
                </SelectContent>
              </Select>
              <Select value={status} onValueChange={setStatus}>
                <SelectTrigger className="w-full sm:w-[160px] bg-[var(--chat-main)] border-[var(--chat-border)]">
                  <SelectValue placeholder="Status" />
                </SelectTrigger>
                <SelectContent className="bg-[var(--chat-surface)] border-[var(--chat-border)] text-[var(--chat-text-primary)]">
                  <SelectItem value="all">All Statuses</SelectItem>
                  <SelectItem value="active">Active</SelectItem>
                  <SelectItem value="inactive">Inactive</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>

          <UsersTable
            users={tableRows}
            isLoading={isLoading}
            onViewUsage={(user) => {
              setUsageSummary(null);
              setUsageUser(user);
            }}
            onResetPassword={(user) => {
              setPasswordUser(user);
              setPasswordValues({ newPassword: "", confirmPassword: "" });
              setPasswordErrors({});
            }}
            onToggleStatus={(user) =>
              setStatusTarget({
                user,
                isActive: user.status !== "Active",
              })
            }
            onDelete={(user) => setDeleteUser(user)}
          />

          {/* Pagination */}
          {total > 0 && (
            <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between border-t border-[var(--chat-border)] pt-4 mt-4">
                <div className="text-sm text-[var(--chat-text-tertiary)]">
                    Showing <span className="font-medium text-[var(--chat-text-secondary)]">{Math.min(total, (page - 1) * pageSize + 1)}</span> to <span className="font-medium text-[var(--chat-text-secondary)]">{Math.min(total, page * pageSize)}</span> of <span className="font-medium text-[var(--chat-text-secondary)]">{total}</span> users
                </div>
                
                <div className="flex items-center gap-4">
                    <div className="flex items-center gap-2">
                        <Label className="text-xs text-[var(--chat-text-tertiary)]">Rows per page</Label>
                        <select
                            className="h-8 rounded-md border border-[var(--chat-border)] bg-[var(--chat-surface-hover)] px-2 text-xs text-[var(--chat-text-primary)] outline-none focus:ring-1 focus:ring-[var(--chat-accent)] transition-all cursor-pointer"
                            value={pageSize}
                            onChange={(e) => setPageSize(Number(e.target.value))}
                        >
                            <option value={10}>10</option>
                            <option value={20}>20</option>
                            <option value={50}>50</option>
                        </select>
                    </div>

                    <div className="flex items-center gap-2">
                        <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            className="h-8 w-8 p-0 lg:w-auto lg:px-3 text-xs border-[var(--chat-border-strong)] bg-transparent hover:bg-[var(--chat-surface-hover)] disabled:opacity-50"
                            disabled={page <= 1}
                            onClick={() => setPage((current) => Math.max(1, current - 1))}
                        >
                            <span className="sr-only lg:not-sr-only">Previous</span>
                            <span className="lg:sr-only">&larr;</span>
                        </Button>
                        <div className="text-xs font-medium text-[var(--chat-text-secondary)] min-w-[3rem] text-center">
                            {page} / {totalPages}
                        </div>
                        <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            className="h-8 w-8 p-0 lg:w-auto lg:px-3 text-xs border-[var(--chat-border-strong)] bg-transparent hover:bg-[var(--chat-surface-hover)] disabled:opacity-50"
                            disabled={page >= totalPages}
                            onClick={() => setPage((current) => Math.min(totalPages, current + 1))}
                        >
                            <span className="sr-only lg:not-sr-only">Next</span>
                            <span className="lg:sr-only">&rarr;</span>
                        </Button>
                    </div>
                </div>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Extracted Modals */}
      <UserUsageModal
        user={usageUser}
        summary={usageSummary}
        isLoading={usageLoading}
        onOpenChange={(open) => { if (!open) setUsageUser(null); }}
      />
      <ResetPasswordModal
        user={passwordUser}
        values={passwordValues}
        errors={passwordErrors}
        actionLoading={actionLoading}
        onValuesChange={setPasswordValues}
        onSubmit={handleResetPassword}
        onOpenChange={(open) => { if (!open) setPasswordUser(null); }}
      />
      
      {/* Confirmation Dialogs */}
      <ConfirmationDialog
        open={Boolean(statusTarget)}
        onOpenChange={(open) => { if (!open) setStatusTarget(null); }}
        title={statusTarget?.isActive ? "Set user active" : "Set user inactive"}
        description={
          statusTarget
            ? statusTarget.isActive
              ? `Set ${statusTarget.user.name} to active? They will be able to sign in.`
              : `Set ${statusTarget.user.name} to inactive? They will be unable to sign in.`
            : "Update user status?"
        }
        confirmText={statusTarget?.isActive ? "Set active" : "Set inactive"}
        variant={statusTarget?.isActive ? "default" : "destructive"}
        loading={actionLoading}
        onConfirm={handleUpdateStatus}
      />
      <ConfirmationDialog
        open={Boolean(deleteUser)}
        onOpenChange={(open) => { if (!open) setDeleteUser(null); }}
        title="Delete user"
        description={
          deleteUser
            ? `Delete ${deleteUser.name}? This action cannot be undone.`
            : "Delete this user? This action cannot be undone."
        }
        confirmText="Delete"
        variant="destructive"
        loading={actionLoading}
        onConfirm={handleDeleteUser}
      />
    </div>
  );
}

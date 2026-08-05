import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dropdown,
  DropdownContent,
  DropdownItem,
  DropdownSeparator,
  DropdownTrigger,
} from "@/components/ui/dropdown";
import { MoreHorizontal, Users as UsersIcon } from "lucide-react";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/data-table";
import { SkeletonTable } from "@/components/ui/skeleton-table";
import { EmptyState } from "@/components/ui/empty-state";

type UserRow = {
  id: string;
  name: string;
  email: string;
  role: string;
  status: string;
  usage: string;
};

type UsersTableProps = {
  users: UserRow[];
  isLoading: boolean;
  onViewUsage: (user: UserRow) => void;
  onResetPassword: (user: UserRow) => void;
  onToggleStatus: (user: UserRow) => void;
  onDelete: (user: UserRow) => void;
};

function statusVariant(status: string) {
  if (status === "Active") return "secondary";
  if (status === "Inactive") return "destructive";
  return "outline";
}

export function UsersTable({
  users,
  isLoading,
  onViewUsage,
  onResetPassword,
  onToggleStatus,
  onDelete,
}: UsersTableProps) {
  const showSkeleton = isLoading && users.length === 0;

  if (showSkeleton) {
     return <SkeletonTable rows={5} columns={5} />;
  }

  if (users.length === 0) {
     return (
        <EmptyState 
           title="No users found" 
           description="There are no users matching your filter criteria."
           icon={UsersIcon}
        />
     );
  }

  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Name</TableHead>
          <TableHead>Email</TableHead>
          <TableHead>Role</TableHead>
          <TableHead>Status</TableHead>
          <TableHead className="text-right">Actions</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {users.map((user) => (
          <TableRow key={user.id}>
            <TableCell className="font-medium text-[var(--chat-text-primary)]">
              {user.name}
            </TableCell>
            <TableCell className="text-[var(--chat-text-secondary)]">
              {user.email}
            </TableCell>
            <TableCell>
               <span className="inline-flex items-center rounded-md bg-[var(--chat-surface-hover)] px-2 py-1 text-xs font-medium text-[var(--chat-text-secondary)] ring-1 ring-inset ring-[var(--chat-border)]">
                   {user.role}
               </span>
            </TableCell>
            <TableCell>
              <Badge variant={statusVariant(user.status)}>{user.status}</Badge>
            </TableCell>
            <TableCell className="text-right">
              <Dropdown>
                <DropdownTrigger asChild>
                  <Button variant="ghost" size="icon" className="h-8 w-8 text-[var(--chat-text-secondary)] hover:text-[var(--chat-text-primary)] hover:bg-[var(--chat-surface-hover)]">
                    <MoreHorizontal className="size-4" />
                  </Button>
                </DropdownTrigger>
                <DropdownContent align="end" className="bg-[var(--chat-surface)] border-[var(--chat-border)] text-[var(--chat-text-primary)]">
                  <DropdownItem onSelect={() => onViewUsage(user)} className="focus:bg-[var(--chat-surface-hover)] cursor-pointer">
                    View usage
                  </DropdownItem>
                  <DropdownItem onSelect={() => onResetPassword(user)} className="focus:bg-[var(--chat-surface-hover)] cursor-pointer">
                    Reset password
                  </DropdownItem>
                  <DropdownItem onSelect={() => onToggleStatus(user)} className="focus:bg-[var(--chat-surface-hover)] cursor-pointer">
                    {user.status === "Active" ? "Set inactive" : "Set active"}
                  </DropdownItem>
                  <DropdownSeparator className="bg-[var(--chat-border)]" />
                  <DropdownItem
                    className="text-destructive focus:bg-destructive/10 focus:text-destructive cursor-pointer"
                    onSelect={() => onDelete(user)}
                  >
                    Delete user
                  </DropdownItem>
                </DropdownContent>
              </Dropdown>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

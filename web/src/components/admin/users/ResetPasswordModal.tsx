import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { PasswordInput } from "@/components/ui/password-input";
import { Button } from "@/components/ui/button";

type UserRow = {
  id: string;
  name: string;
};

interface ResetPasswordModalProps {
  user: UserRow | null;
  values: { newPassword: string; confirmPassword: string };
  errors: { newPassword?: string; confirmPassword?: string };
  actionLoading: boolean;
  onValuesChange: (values: any) => void;
  onSubmit: () => void;
  onOpenChange: (open: boolean) => void;
}

export function ResetPasswordModal({
  user,
  values,
  errors,
  actionLoading,
  onValuesChange,
  onSubmit,
  onOpenChange,
}: ResetPasswordModalProps) {
  return (
    <Dialog open={Boolean(user)} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md bg-[var(--chat-surface)] border-[var(--chat-border)]">
        <DialogHeader>
          <DialogTitle className="text-[var(--chat-text-primary)]">Reset Password</DialogTitle>
          <DialogDescription className="text-[var(--chat-text-tertiary)]">
            Set a new password for {user?.name ?? "user"}.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4 mt-2">
          <div className="space-y-2">
            <Label htmlFor="newPassword" className="text-[var(--chat-text-secondary)]">New password</Label>
            <PasswordInput
              id="newPassword"
              value={values.newPassword}
              onChange={(event) =>
                onValuesChange((prev: any) => ({
                  ...prev,
                  newPassword: event.target.value,
                }))
              }
              className="bg-[var(--chat-main)] border-[var(--chat-border)] text-[var(--chat-text-primary)]"
            />
            {errors.newPassword ? (
              <p className="text-sm text-destructive">{errors.newPassword}</p>
            ) : null}
          </div>
          <div className="space-y-2">
            <Label htmlFor="confirmPassword" className="text-[var(--chat-text-secondary)]">Confirm password</Label>
            <PasswordInput
              id="confirmPassword"
              value={values.confirmPassword}
              onChange={(event) =>
                onValuesChange((prev: any) => ({
                  ...prev,
                  confirmPassword: event.target.value,
                }))
              }
               className="bg-[var(--chat-main)] border-[var(--chat-border)] text-[var(--chat-text-primary)]"
            />
            {errors.confirmPassword ? (
              <p className="text-sm text-destructive">{errors.confirmPassword}</p>
            ) : null}
          </div>
        </div>
        <DialogFooter className="gap-2 sm:gap-0 mt-6">
           <Button
              type="button"
              variant="outline"
              className="w-full sm:w-auto bg-transparent border-[var(--chat-border)] text-[var(--chat-text-secondary)] hover:bg-[var(--chat-surface-hover)] hover:text-[var(--chat-text-primary)]"
              onClick={() => onOpenChange(false)}
              disabled={actionLoading}
            >
              Cancel
            </Button>
            <Button
              type="button"
              className="w-full sm:w-auto bg-[var(--chat-accent)] text-white hover:bg-[var(--chat-accent-hover)]"
              onClick={onSubmit}
              disabled={actionLoading}
            >
              {actionLoading ? "Updating..." : "Update password"}
            </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

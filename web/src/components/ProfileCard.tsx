"use client";

import React from "react";
import { AnimatePresence, motion } from "framer-motion";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useAuthContext } from "@/providers/Auth";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { PasswordInput } from "@/components/ui/password-input";
import { toast } from "sonner";
import { uploadProfileImage } from "@/lib/auth/authService";
import { LogOut, Settings, KeyRound, Shield, Database } from "lucide-react";

function getInitials(name: string) {
  const trimmed = name.trim();
  if (!trimmed) return "U";
  const parts = trimmed.split(" ").filter(Boolean);
  if (parts.length === 1) return parts[0][0]?.toUpperCase() ?? "U";
  return `${parts[0][0] ?? ""}${parts[parts.length - 1][0] ?? ""}`.toUpperCase();
}

export default function ProfileCard() {
  const { user, signOut, isAuthenticated, isLoading, updatePassword, updateUser } = useAuthContext();
  const router = useRouter();
  const pathname = usePathname();
  const [isOpen, setIsOpen] = React.useState(false);
  const [isEditOpen, setIsEditOpen] = React.useState(false);
  const [isPasswordOpen, setIsPasswordOpen] = React.useState(false);
  const [isSaving, setIsSaving] = React.useState(false);
  const [isUpdatingPassword, setIsUpdatingPassword] = React.useState(false);
  const [isUploadingImage, setIsUploadingImage] = React.useState(false);
  const [formValues, setFormValues] = React.useState({ fullName: "", profileImage: "" });
  const [profileImagePreview, setProfileImagePreview] = React.useState<string | null>(null);
  const [passwordValues, setPasswordValues] = React.useState({ currentPassword: "", newPassword: "", confirmPassword: "" });
  const [passwordErrors, setPasswordErrors] = React.useState<{ currentPassword?: string; newPassword?: string; confirmPassword?: string }>({});
  const containerRef = React.useRef<HTMLDivElement | null>(null);

  const name = (user as { name?: string } | null)?.name || user?.displayName || user?.firstName || user?.email || "User";
  const email = user?.email || "unknown@example.com";
  const userRole = user?.role ?? user?.roles?.[0]?.name ?? user?.metadata?.role;
  const isAdmin = userRole === "admin";
  const avatarUrl = user?.avatarUrl ?? null;

  React.useEffect(() => { setIsOpen(false); }, [pathname]);
  React.useEffect(() => {
    if (!isEditOpen) return;
    setFormValues({ fullName: user?.displayName ?? "", profileImage: user?.avatarUrl ?? "" });
    setProfileImagePreview(null);
  }, [isEditOpen, user?.avatarUrl, user?.displayName]);
  React.useEffect(() => {
    if (!profileImagePreview) return;
    return () => { URL.revokeObjectURL(profileImagePreview); };
  }, [profileImagePreview]);
  React.useEffect(() => {
    if (!isPasswordOpen) return;
    setPasswordValues({ currentPassword: "", newPassword: "", confirmPassword: "" });
    setPasswordErrors({});
  }, [isPasswordOpen]);
  React.useEffect(() => {
    const handlePointerDown = (event: MouseEvent | TouchEvent) => {
      if (!containerRef.current) return;
      if (containerRef.current.contains(event.target as Node)) return;
      setIsOpen(false);
    };
    const handleKeyDown = (event: KeyboardEvent) => { if (event.key === "Escape") setIsOpen(false); };
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("touchstart", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("touchstart", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, []);

  if (isLoading || (isAuthenticated && !user)) {
    return (
      <div className="w-full px-2 pb-2">
        <div
          className="flex w-full items-center gap-3 rounded-lg p-3 animate-pulse"
          style={{ backgroundColor: "var(--chat-surface)" }}
        >
          <div className="h-8 w-8 rounded-full" style={{ backgroundColor: "var(--chat-surface-hover)" }} />
          <div className="flex-1 space-y-2">
            <div className="h-3 w-24 rounded" style={{ backgroundColor: "var(--chat-surface-hover)" }} />
            <div className="h-2.5 w-32 rounded" style={{ backgroundColor: "var(--chat-surface-hover)" }} />
          </div>
        </div>
      </div>
    );
  }

  if (!isAuthenticated) {
    return (
      <div className="w-full px-2 pb-2">
        <button
          type="button"
          onClick={() => router.push("/login")}
          className="flex w-full items-center gap-3 rounded-lg p-3 text-left transition-colors hover:bg-[var(--chat-surface-hover)]"
          style={{ backgroundColor: "var(--chat-surface)" }}
        >
          <div
            className="flex h-8 w-8 items-center justify-center rounded-full text-sm font-semibold"
            style={{ backgroundColor: "var(--chat-surface-hover)", color: "var(--chat-text-secondary)" }}
          >
            ?
          </div>
          <span className="text-sm" style={{ color: "var(--chat-text-secondary)" }}>Sign in</span>
        </button>
      </div>
    );
  }

  const handleLogout = async () => { setIsOpen(false); await signOut(); router.replace("/login"); };
  const handleEditOpen = () => { setIsOpen(false); setIsEditOpen(true); };

  const handleSaveProfile = async () => {
    if (isSaving) return;
    setIsSaving(true);
    const result = await updateUser({ displayName: formValues.fullName.trim() || null, avatarUrl: formValues.profileImage.trim() || null });
    if (result.error) { toast.error(result.error.message || "Failed to update profile."); setIsSaving(false); return; }
    toast.success("Profile updated.");
    setIsEditOpen(false);
    setIsSaving(false);
  };

  const validatePasswordForm = () => {
    const nextErrors: { currentPassword?: string; newPassword?: string; confirmPassword?: string } = {};
    if (!passwordValues.currentPassword) nextErrors.currentPassword = "Current password is required.";
    if (!passwordValues.newPassword) nextErrors.newPassword = "New password is required.";
    else if (passwordValues.newPassword.length < 8) nextErrors.newPassword = "Password must be at least 8 characters.";
    else if (!/[A-Z]/.test(passwordValues.newPassword)) nextErrors.newPassword = "Password must contain at least one uppercase letter.";
    else if (!/[a-z]/.test(passwordValues.newPassword)) nextErrors.newPassword = "Password must contain at least one lowercase letter.";
    else if (!/[0-9]/.test(passwordValues.newPassword)) nextErrors.newPassword = "Password must contain at least one number.";
    if (passwordValues.confirmPassword !== passwordValues.newPassword) nextErrors.confirmPassword = "Passwords do not match.";
    setPasswordErrors(nextErrors);
    return Object.keys(nextErrors).length === 0;
  };

  const handleResetPassword = async () => {
    if (isUpdatingPassword) return;
    if (!validatePasswordForm()) return;
    setIsUpdatingPassword(true);
    const result = await updatePassword({ currentPassword: passwordValues.currentPassword, newPassword: passwordValues.newPassword });
    if (result.error) { toast.error(result.error.message || "Failed to update password."); setIsUpdatingPassword(false); return; }
    toast.success("Password updated.");
    setIsPasswordOpen(false);
    await signOut();
    router.replace("/login");
    setIsUpdatingPassword(false);
  };

  const menuItemClass = "flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors text-left hover:bg-[var(--chat-surface-hover)]";

  return (
    <div ref={containerRef} className="relative w-full px-2 pb-2">
      {/* Trigger button */}
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={isOpen}
        aria-label="Open profile menu"
        onClick={() => setIsOpen((prev) => !prev)}
        className="flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left transition-colors hover:bg-[var(--chat-surface-hover)]"
      >
        <Avatar className="h-8 w-8 flex-shrink-0">
          <AvatarImage src={avatarUrl ?? undefined} alt={name} />
          <AvatarFallback
            className="text-xs font-semibold"
            style={{ backgroundColor: "var(--chat-accent-soft)", color: "var(--chat-accent)" }}
          >
            {getInitials(name)}
          </AvatarFallback>
        </Avatar>
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium" style={{ color: "var(--chat-text-primary)" }}>{name}</div>
          <div className="truncate text-xs" style={{ color: "var(--chat-text-tertiary)" }}>{email}</div>
        </div>
      </button>

      {/* Popup menu */}
      <AnimatePresence>
        {isOpen && (
          <motion.div
            role="menu"
            aria-label="Profile menu"
            initial={{ opacity: 0, y: 8, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 8, scale: 0.98 }}
            transition={{ duration: 0.15 }}
            className="absolute bottom-full left-2 right-2 z-50 mb-2 rounded-xl p-2 shadow-xl"
            style={{
              backgroundColor: "var(--chat-surface)",
              border: "1px solid var(--chat-border-strong)",
            }}
          >
            {/* User info */}
            <div className="px-3 pb-2 pt-1">
              <div className="text-sm font-semibold" style={{ color: "var(--chat-text-primary)" }}>{name}</div>
              <div className="text-xs" style={{ color: "var(--chat-text-tertiary)" }}>{email}</div>
            </div>
            <div className="my-1.5 h-px" style={{ backgroundColor: "var(--chat-border)" }} />

            {isAdmin && (
              <>
                <Link
                  role="menuitem"
                  href="/admin"
                  onClick={() => setIsOpen(false)}
                  className={menuItemClass}
                  style={{ color: "var(--chat-text-secondary)" }}
                >
                  <Shield className="size-4 flex-shrink-0" style={{ color: "var(--chat-accent)" }} />
                  Admin Console
                </Link>
                <Link
                  role="menuitem"
                  href="/ingestion"
                  onClick={() => setIsOpen(false)}
                  className={menuItemClass}
                  style={{ color: "var(--chat-text-secondary)" }}
                >
                  <Database className="size-4 flex-shrink-0" style={{ color: "var(--chat-accent)" }} />
                  Ingestion
                </Link>
                <div className="my-1.5 h-px" style={{ backgroundColor: "var(--chat-border)" }} />
              </>
            )}

            <button
              role="menuitem"
              type="button"
              onClick={handleEditOpen}
              className={menuItemClass}
              style={{ color: "var(--chat-text-secondary)" }}
            >
              <Settings className="size-4 flex-shrink-0" style={{ color: "var(--chat-text-tertiary)" }} />
              Edit Profile
            </button>
            <button
              role="menuitem"
              type="button"
              onClick={() => { setIsOpen(false); setIsPasswordOpen(true); }}
              className={menuItemClass}
              style={{ color: "var(--chat-text-secondary)" }}
            >
              <KeyRound className="size-4 flex-shrink-0" style={{ color: "var(--chat-text-tertiary)" }} />
              Reset Password
            </button>

            <div className="my-1.5 h-px" style={{ backgroundColor: "var(--chat-border)" }} />

            <button
              role="menuitem"
              type="button"
              onClick={handleLogout}
              className={`${menuItemClass} hover:bg-[var(--chat-danger-soft)]`}
              style={{ color: "#ef4444" }}
            >
              <LogOut className="size-4 flex-shrink-0" />
              Logout
            </button>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Edit Profile Dialog */}
      <Dialog open={isEditOpen} onOpenChange={setIsEditOpen}>
        <DialogContent
          className="sm:max-w-md"
          style={{ backgroundColor: "var(--chat-surface)", borderColor: "var(--chat-border-strong)" }}
        >
          <DialogHeader>
            <DialogTitle style={{ color: "var(--chat-text-primary)" }}>Edit Profile</DialogTitle>
          </DialogHeader>
          <div className="space-y-4">
            <div className="flex items-center gap-3">
              <Avatar className="h-14 w-14">
                <AvatarImage src={profileImagePreview || formValues.profileImage || undefined} alt={formValues.fullName || name} />
                <AvatarFallback className="text-base font-semibold" style={{ backgroundColor: "var(--chat-accent-soft)", color: "var(--chat-accent)" }}>
                  {getInitials(formValues.fullName || name)}
                </AvatarFallback>
              </Avatar>
              <div>
                <div className="text-sm font-medium" style={{ color: "var(--chat-text-primary)" }}>Profile image</div>
                <div className="text-xs" style={{ color: "var(--chat-text-tertiary)" }}>Select an image to preview.</div>
              </div>
            </div>
            <div className="space-y-2">
              <Label htmlFor="profileImageUpload" style={{ color: "var(--chat-text-secondary)" }}>Upload image</Label>
              <Input
                id="profileImageUpload"
                type="file"
                accept="image/*"
                className="border-[var(--chat-border-strong)] bg-[var(--chat-surface-hover)] text-[var(--chat-text-primary)]"
                onChange={async (event) => {
                  const file = event.target.files?.[0];
                  if (!file || isUploadingImage) return;
                  const previewUrl = URL.createObjectURL(file);
                  setProfileImagePreview(previewUrl);
                  setIsUploadingImage(true);
                  const result = await uploadProfileImage(file);
                  if (result.error || !result.user) { toast.error(result.error?.message || "Failed to upload image."); setIsUploadingImage(false); return; }
                  setFormValues((prev) => ({ ...prev, profileImage: result.user?.avatarUrl ?? "" }));
                  setIsUploadingImage(false);
                }}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="fullName" style={{ color: "var(--chat-text-secondary)" }}>Full name</Label>
              <Input
                id="fullName"
                value={formValues.fullName}
                onChange={(event) => setFormValues((prev) => ({ ...prev, fullName: event.target.value }))}
                className="border-[var(--chat-border-strong)] bg-[var(--chat-surface-hover)] text-[var(--chat-text-primary)]"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="email" style={{ color: "var(--chat-text-secondary)" }}>Email</Label>
              <Input
                id="email"
                value={email}
                disabled
                className="border-[var(--chat-border-strong)] bg-[var(--chat-surface-hover)] text-[var(--chat-text-tertiary)] opacity-60"
              />
            </div>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setIsEditOpen(false)} disabled={isSaving}
                className="border-[var(--chat-border-strong)] text-[var(--chat-text-secondary)]">Cancel</Button>
              <Button type="button" onClick={handleSaveProfile} disabled={isSaving || isUploadingImage}
                style={{ backgroundColor: "var(--chat-accent)", color: "white" }}>
                {isSaving ? "Saving..." : "Save Changes"}
              </Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>

      {/* Reset Password Dialog */}
      <Dialog open={isPasswordOpen} onOpenChange={setIsPasswordOpen}>
        <DialogContent
          className="sm:max-w-md"
          style={{ backgroundColor: "var(--chat-surface)", borderColor: "var(--chat-border-strong)" }}
        >
          <DialogHeader>
            <DialogTitle style={{ color: "var(--chat-text-primary)" }}>Reset Password</DialogTitle>
          </DialogHeader>
          <div className="space-y-4">
            {[
              { id: "currentPassword", label: "Current password", field: "currentPassword" as const },
              { id: "newPassword", label: "New password", field: "newPassword" as const },
              { id: "confirmPassword", label: "Confirm password", field: "confirmPassword" as const },
            ].map(({ id, label, field }) => (
              <div key={id} className="space-y-2">
                <Label htmlFor={id} style={{ color: "var(--chat-text-secondary)" }}>{label}</Label>
                <PasswordInput
                  id={id}
                  value={passwordValues[field]}
                  onChange={(event) => setPasswordValues((prev) => ({ ...prev, [field]: event.target.value }))}
                  className="border-[var(--chat-border-strong)] bg-[var(--chat-surface-hover)] text-[var(--chat-text-primary)]"
                />
                {passwordErrors[field] && (
                  <p className="text-sm text-red-400">{passwordErrors[field]}</p>
                )}
              </div>
            ))}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setIsPasswordOpen(false)} disabled={isUpdatingPassword}
                className="border-[var(--chat-border-strong)] text-[var(--chat-text-secondary)]">Cancel</Button>
              <Button type="button" onClick={handleResetPassword} disabled={isUpdatingPassword}
                style={{ backgroundColor: "var(--chat-accent)", color: "white" }}>
                {isUpdatingPassword ? "Updating..." : "Update Password"}
              </Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

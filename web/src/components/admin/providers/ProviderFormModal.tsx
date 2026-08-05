import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Button } from "@/components/ui/button";

type ApiKeyValidationStatus = "idle" | "validating" | "valid" | "invalid";

interface ProviderFormModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  isEditing: boolean;
  providerOptions: string[];
  formValues: any;
  setFormValues: React.Dispatch<React.SetStateAction<any>>;
  apiKeyValidation: { status: ApiKeyValidationStatus; message: string };
  formLoading: boolean;
  onSubmit: () => void;
}

export function ProviderFormModal({
  open,
  onOpenChange,
  isEditing,
  providerOptions,
  formValues,
  setFormValues,
  apiKeyValidation,
  formLoading,
  onSubmit,
}: ProviderFormModalProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg bg-[var(--chat-surface)] border-[var(--chat-border)]">
        <DialogHeader>
          <DialogTitle className="text-[var(--chat-text-primary)]">
            {isEditing ? "Edit LLM Provider" : "Add LLM Provider"}
          </DialogTitle>
          <DialogDescription className="text-[var(--chat-text-tertiary)]">
            Save credentials and endpoints for your LLM provider.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-4 md:grid-cols-2 mt-2">
            <div className="space-y-2 md:col-span-2">
              <Label className="text-[var(--chat-text-secondary)]">Provider Name</Label>
              <Select
                value={formValues.name}
                onValueChange={(value) =>
                  setFormValues((prev: any) => ({
                    ...prev,
                    name: value,
                  }))
                }
              >
                <SelectTrigger className="w-full bg-[var(--chat-main)] border-[var(--chat-border)] text-[var(--chat-text-primary)]">
                  <SelectValue placeholder="Select provider" />
                </SelectTrigger>
                <SelectContent className="bg-[var(--chat-surface)] border-[var(--chat-border)] text-[var(--chat-text-primary)]">
                {providerOptions.map((provider) => (
                    <SelectItem key={provider} value={provider} className="focus:bg-[var(--chat-surface-hover)] cursor-pointer">
                      {provider}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2 md:col-span-2">
              <Label className="text-[var(--chat-text-secondary)]">Type</Label>
              <Select
                value={formValues.type}
                onValueChange={(value) =>
                  setFormValues((prev: any) => ({
                    ...prev,
                    type: value,
                  }))
                }
              >
                <SelectTrigger className="w-full bg-[var(--chat-main)] border-[var(--chat-border)] text-[var(--chat-text-primary)]">
                  <SelectValue placeholder="Select type" />
                </SelectTrigger>
                <SelectContent className="bg-[var(--chat-surface)] border-[var(--chat-border)] text-[var(--chat-text-primary)]">
                  <SelectItem value="cloud" className="focus:bg-[var(--chat-surface-hover)] cursor-pointer">Cloud</SelectItem>
                  <SelectItem value="local" className="focus:bg-[var(--chat-surface-hover)] cursor-pointer">Local</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2 md:col-span-2">
              <Label htmlFor="providerApiKey" className="text-[var(--chat-text-secondary)]">API Key</Label>
              <Input
                id="providerApiKey"
                type="password"
                value={formValues.api_key}
                onChange={(event) =>
                  setFormValues((prev: any) => ({
                    ...prev,
                    api_key: event.target.value,
                  }))
                }
                className="bg-[var(--chat-main)] border-[var(--chat-border)] text-[var(--chat-text-primary)]"
              />
              {apiKeyValidation.status !== "idle" && (
                <p
                  className={
                    apiKeyValidation.status === "valid"
                      ? "text-xs text-emerald-500"
                      : apiKeyValidation.status === "invalid"
                        ? "text-xs text-red-500"
                        : "text-xs text-[var(--chat-text-tertiary)]"
                  }
                >
                  {apiKeyValidation.message}
                </p>
              )}
            </div>
            <div className="flex items-center justify-between rounded-xl border border-[var(--chat-border)] bg-[var(--chat-main)] px-3 py-2 md:col-span-2">
              <div>
                <p className="text-sm font-medium text-[var(--chat-text-primary)]">Provider status</p>
                <p className="text-xs text-[var(--chat-text-tertiary)]">
                  Toggle to enable or disable this provider.
                </p>
              </div>
              <Switch
                checked={formValues.is_active}
                onCheckedChange={(value) =>
                  setFormValues((prev: any) => ({
                    ...prev,
                    is_active: value,
                  }))
                }
              />
            </div>
          </div>
          <DialogFooter className="mt-6">
            <Button variant="outline" onClick={() => onOpenChange(false)} className="bg-transparent border-[var(--chat-border)] text-[var(--chat-text-secondary)] hover:bg-[var(--chat-surface-hover)] hover:text-[var(--chat-text-primary)]">
              Cancel
            </Button>
            <Button variant="default" onClick={onSubmit} disabled={formLoading} className="bg-[var(--chat-accent)] text-white hover:bg-[var(--chat-accent-hover)]">
              {formLoading ? "Saving..." : "Save Provider"}
            </Button>
          </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

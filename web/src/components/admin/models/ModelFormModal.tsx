import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Button } from "@/components/ui/button";

type Provider = {
  id: string;
  name: string;
};

type ModelValidationStatus = "idle" | "validating" | "valid" | "invalid";

interface ModelFormModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  isEditing: boolean;
  providers: Provider[];
  formValues: any;
  setFormValues: React.Dispatch<React.SetStateAction<any>>;
  modelValidation: { status: ModelValidationStatus; message: string };
  formLoading: boolean;
  onSubmit: () => void;
}

export function ModelFormModal({
  open,
  onOpenChange,
  isEditing,
  providers,
  formValues,
  setFormValues,
  modelValidation,
  formLoading,
  onSubmit,
}: ModelFormModalProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg bg-[var(--chat-surface)] border-[var(--chat-border)]">
        <DialogHeader>
          <DialogTitle className="text-[var(--chat-text-primary)]">{isEditing ? "Edit LLM Model" : "Add LLM Model"}</DialogTitle>
          <DialogDescription className="text-[var(--chat-text-tertiary)]">
            Attach models to providers so they can be selected in the platform.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-4 md:grid-cols-2 mt-2">
            <div className="space-y-2 md:col-span-2">
              <Label className="text-[var(--chat-text-secondary)]">Provider</Label>
              <Select
                value={formValues.provider_id}
                onValueChange={(value) =>
                  setFormValues((prev: any) => ({
                    ...prev,
                    provider_id: value,
                  }))
                }
              >
                <SelectTrigger className="w-full bg-[var(--chat-main)] border-[var(--chat-border)] text-[var(--chat-text-primary)]">
                  <SelectValue placeholder="Select provider" />
                </SelectTrigger>
                <SelectContent className="bg-[var(--chat-surface)] border-[var(--chat-border)] text-[var(--chat-text-primary)]">
                  {providers.map((provider) => (
                    <SelectItem key={provider.id} value={provider.id} className="focus:bg-[var(--chat-surface-hover)] hover:bg-[var(--chat-surface-hover)] cursor-pointer">
                      {provider.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2 md:col-span-2">
              <Label htmlFor="modelName" className="text-[var(--chat-text-secondary)]">Display model name</Label>
              <Input
                id="modelName"
                value={formValues.name}
                onChange={(event) =>
                  setFormValues((prev: any) => ({
                    ...prev,
                    name: event.target.value,
                  }))
                }
                className="bg-[var(--chat-main)] border-[var(--chat-border)] text-[var(--chat-text-primary)]"
              />
            </div>
            <div className="space-y-2 md:col-span-2">
              <Label htmlFor="modelId" className="text-[var(--chat-text-secondary)]">Model name</Label>
              <Input
                id="modelId"
                value={formValues.model}
                onChange={(event) =>
                  setFormValues((prev: any) => ({
                    ...prev,
                    model: event.target.value,
                  }))
                }
                className="bg-[var(--chat-main)] border-[var(--chat-border)] text-[var(--chat-text-primary)]"
              />
              {modelValidation.status !== "idle" && (
                <p
                  className={
                    modelValidation.status === "valid"
                      ? "text-xs text-emerald-500"
                      : modelValidation.status === "invalid"
                        ? "text-xs text-red-500"
                        : "text-xs text-[var(--chat-text-tertiary)]"
                  }
                >
                  {modelValidation.message}
                </p>
              )}
            </div>
            <div className="space-y-2">
              <Label className="text-[var(--chat-text-secondary)]">Model type</Label>
              <Select
                value={formValues.model_type}
                onValueChange={(value) =>
                  setFormValues((prev: any) => ({
                    ...prev,
                    model_type: value,
                  }))
                }
              >
                <SelectTrigger className="w-full bg-[var(--chat-main)] border-[var(--chat-border)] text-[var(--chat-text-primary)]">
                  <SelectValue placeholder="Select type" />
                </SelectTrigger>
                <SelectContent className="bg-[var(--chat-surface)] border-[var(--chat-border)] text-[var(--chat-text-primary)]">
                  <SelectItem value="chat" className="focus:bg-[var(--chat-surface-hover)] cursor-pointer">Chat</SelectItem>
                  <SelectItem value="embedding" className="focus:bg-[var(--chat-surface-hover)] cursor-pointer">Embedding</SelectItem>
                  <SelectItem value="reranker" className="focus:bg-[var(--chat-surface-hover)] cursor-pointer">Reranker</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="contextSize" className="text-[var(--chat-text-secondary)]">Context size</Label>
              <Input
                id="contextSize"
                type="number"
                value={formValues.context_size}
                onChange={(event) =>
                  setFormValues((prev: any) => ({
                    ...prev,
                    context_size: event.target.value,
                  }))
                }
                className="bg-[var(--chat-main)] border-[var(--chat-border)] text-[var(--chat-text-primary)]"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="inputCost" className="text-[var(--chat-text-secondary)]">Input cost</Label>
              <Input
                id="inputCost"
                type="number"
                value={formValues.input_cost}
                onChange={(event) =>
                  setFormValues((prev: any) => ({
                    ...prev,
                    input_cost: event.target.value,
                  }))
                }
                className="bg-[var(--chat-main)] border-[var(--chat-border)] text-[var(--chat-text-primary)]"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="outputCost" className="text-[var(--chat-text-secondary)]">Output cost</Label>
              <Input
                id="outputCost"
                type="number"
                value={formValues.output_cost}
                onChange={(event) =>
                  setFormValues((prev: any) => ({
                    ...prev,
                    output_cost: event.target.value,
                  }))
                }
                className="bg-[var(--chat-main)] border-[var(--chat-border)] text-[var(--chat-text-primary)]"
              />
            </div>
            <div className="space-y-2 md:col-span-2">
              <Label htmlFor="embeddingDimension" className="text-[var(--chat-text-secondary)]">Embedding dimension</Label>
              <Input
                id="embeddingDimension"
                type="number"
                value={formValues.embedding_dimension}
                onChange={(event) =>
                  setFormValues((prev: any) => ({
                    ...prev,
                    embedding_dimension: event.target.value,
                  }))
                }
                className="bg-[var(--chat-main)] border-[var(--chat-border)] text-[var(--chat-text-primary)]"
              />
            </div>
            <div className="flex items-center justify-between rounded-xl border border-[var(--chat-border)] bg-[var(--chat-main)] px-3 py-2 md:col-span-2">
              <div>
                <p className="text-sm font-medium text-[var(--chat-text-primary)]">Model status</p>
                <p className="text-xs text-[var(--chat-text-tertiary)]">
                  Toggle to control availability in the UI.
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
              {formLoading ? "Saving..." : "Save Model"}
            </Button>
          </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

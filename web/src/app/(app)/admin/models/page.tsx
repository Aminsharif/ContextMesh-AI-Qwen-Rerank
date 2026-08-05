"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Badge } from "@/components/ui/badge";
import { ConfirmationDialog } from "@/components/ui/confirmation-dialog";
import { llmModelsApi, llmProvidersApi } from "@/lib/api";
import { toast } from "sonner";
import { PageHeader } from "@/components/ui/page-header";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/data-table";
import { SkeletonTable } from "@/components/ui/skeleton-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ModelFormModal } from "@/components/admin/models/ModelFormModal";
import { Layers, Plus } from "lucide-react";

type Provider = {
  id: string;
  name: string;
};

type LLMModel = {
  id: string;
  provider_id: string;
  name: string;
  model: string;
  model_type: string;
  context_size: number;
  input_cost: number;
  output_cost: number;
  embedding_dimension?: number | null;
  is_active?: boolean | null;
};

type ModelValidationStatus = "idle" | "validating" | "valid" | "invalid";

const ALL_PROVIDERS_VALUE = "all";

export default function ModelsPage() {
  const [providers, setProviders] = useState<Provider[]>([]);
  const [models, setModels] = useState<LLMModel[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [providerFilter, setProviderFilter] = useState(ALL_PROVIDERS_VALUE);
  
  // Modal State
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<LLMModel | null>(null);
  const [formValues, setFormValues] = useState({
    provider_id: "",
    name: "",
    model: "",
    model_type: "chat",
    context_size: "8192",
    input_cost: "0",
    output_cost: "0",
    embedding_dimension: "",
    is_active: true,
  });
  
  const [modelValidation, setModelValidation] = useState<{
    status: ModelValidationStatus;
    message: string;
  }>({ status: "idle", message: "" });
  const modelValidationId = useRef(0);
  const [formLoading, setFormLoading] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<LLMModel | null>(null);

  const providerMap = useMemo(() => {
    return new Map(providers.map((provider) => [provider.id, provider.name]));
  }, [providers]);

  // Data Loading
  const loadProviders = useCallback(async () => {
    try {
      const payload = await llmProvidersApi.list({ limit: 200 });
      const items = Array.isArray(payload.data) ? payload.data : [];
      setProviders(items as Provider[]);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to load providers.");
    }
  }, []);

  const loadModels = useCallback(async () => {
    setIsLoading(true);
    try {
      const payload = await llmModelsApi.list({
        limit: 200,
        provider_id:
          providerFilter === ALL_PROVIDERS_VALUE ? undefined : providerFilter,
      });
      const items = Array.isArray(payload.data) ? payload.data : [];
      setModels(items as LLMModel[]);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to load models.");
    } finally {
      setIsLoading(false);
    }
  }, [providerFilter]);

  useEffect(() => {
    loadProviders();
    loadModels();
  }, [loadProviders, loadModels]);

  // Form Handlers
  const openCreate = () => {
    setEditing(null);
    setFormValues({
      provider_id: providers[0]?.id ?? "",
      name: "",
      model: "",
      model_type: "chat",
      context_size: "8192",
      input_cost: "0",
      output_cost: "0",
      embedding_dimension: "",
      is_active: true,
    });
    setModelValidation({ status: "idle", message: "" });
    setFormOpen(true);
  };

  const openEdit = (model: LLMModel) => {
    setEditing(model);
    setFormValues({
      provider_id: model.provider_id,
      name: model.name ?? "",
      model: model.model ?? "",
      model_type: model.model_type ?? "chat",
      context_size: String(model.context_size ?? 0),
      input_cost: String(model.input_cost ?? 0),
      output_cost: String(model.output_cost ?? 0),
      embedding_dimension:
        model.embedding_dimension !== null && model.embedding_dimension !== undefined
          ? String(model.embedding_dimension)
          : "",
      is_active: model.is_active ?? true,
    });
    setModelValidation({ status: "idle", message: "" });
    setFormOpen(true);
  };

  // Validation Debounce
  useEffect(() => {
    const providerId = formValues.provider_id.trim();
    const modelName = formValues.model.trim();
    const modelType = formValues.model_type;
    if (!providerId || !modelName || !modelType) {
      setModelValidation({ status: "idle", message: "" });
      return;
    }
    const currentId = ++modelValidationId.current;
    const timer = window.setTimeout(async () => {
      setModelValidation({ status: "validating", message: "Validating model..." });
      try {
        const result = (await llmModelsApi.validate({
          provider_id: providerId,
          model: modelName,
          model_type: modelType,
        })) as { valid?: boolean; message?: string };
        if (modelValidationId.current !== currentId) return;
        const isValid = Boolean(result?.valid);
        setModelValidation({
          status: isValid ? "valid" : "invalid",
          message: result?.message || (isValid ? "Model is valid." : "Model validation failed."),
        });
      } catch (error) {
        if (modelValidationId.current !== currentId) return;
        setModelValidation({
          status: "invalid",
          message: error instanceof Error ? error.message : "Model validation failed.",
        });
      }
    }, 700);
    return () => window.clearTimeout(timer);
  }, [formValues.model, formValues.model_type, formValues.provider_id]);

  const handleSubmit = async () => {
    const contextSize = Number(formValues.context_size);
    const inputCost = Number(formValues.input_cost);
    const outputCost = Number(formValues.output_cost);
    const embeddingDimension =
      formValues.embedding_dimension.trim() === ""
        ? null
        : Number(formValues.embedding_dimension);
        
    if (!formValues.provider_id || !formValues.name.trim() || !formValues.model.trim() || !formValues.model_type) {
      toast.error("Provider, name, and model are required.");
      return;
    }
    if (
      Number.isNaN(contextSize) ||
      Number.isNaN(inputCost) ||
      Number.isNaN(outputCost) ||
      (embeddingDimension !== null && Number.isNaN(embeddingDimension))
    ) {
      toast.error("Please enter valid numeric values.");
      return;
    }
    if (modelValidation.status === "validating") {
      toast.error("Model validation is in progress.");
      return;
    }
    if (modelValidation.status !== "valid") {
      toast.error("Model must be validated.");
      return;
    }
    setFormLoading(true);
    const payload = {
      provider_id: formValues.provider_id,
      name: formValues.name.trim(),
      model: formValues.model.trim(),
      model_type: formValues.model_type,
      context_size: contextSize,
      input_cost: inputCost,
      output_cost: outputCost,
      embedding_dimension: embeddingDimension,
      is_active: formValues.is_active,
    };
    try {
      if (editing) {
        await llmModelsApi.update(editing.id, payload);
        toast.success("Model updated.");
      } else {
        await llmModelsApi.create(payload);
        toast.success("Model created.");
      }
      setFormOpen(false);
      setEditing(null);
      await loadModels();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to save model.");
    } finally {
      setFormLoading(false);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setFormLoading(true);
    try {
      await llmModelsApi.delete(deleteTarget.id);
      toast.success("Model deleted.");
      setDeleteTarget(null);
      await loadModels();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to delete model.");
    } finally {
      setFormLoading(false);
    }
  };

  return (
    <div className="space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      <PageHeader 
        heading="LLM Models" 
        subheading="Models"
        description="Maintain the catalog of language models available for each provider."
      >
        <div className="flex w-full flex-col gap-3 sm:flex-row sm:items-center sm:justify-end">
          <div className="w-full sm:min-w-[220px] sm:w-auto">
            <Select
              value={providerFilter}
              onValueChange={(value) => setProviderFilter(value)}
            >
              <SelectTrigger className="w-full bg-[var(--chat-surface-hover)] border-[var(--chat-border)]">
                <SelectValue placeholder="All providers" />
              </SelectTrigger>
              <SelectContent className="bg-[var(--chat-surface)] border-[var(--chat-border)]">
                <SelectItem value={ALL_PROVIDERS_VALUE}>All providers</SelectItem>
                {providers.map((provider) => (
                  <SelectItem key={provider.id} value={provider.id}>
                    {provider.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <Button variant="default" className="w-full sm:w-auto bg-[var(--chat-accent)] text-white hover:bg-[var(--chat-accent-hover)] gap-2" onClick={openCreate}>
            <Plus className="h-4 w-4" /> Add Model
          </Button>
        </div>
      </PageHeader>
      
      <Card className="rounded-2xl border-[var(--chat-border)] bg-[var(--chat-surface)] shadow-none">
        <CardContent className="space-y-4 p-4 sm:p-6">
          {isLoading ? (
             <SkeletonTable rows={4} columns={6} />
          ) : models.length === 0 ? (
             <EmptyState
                title="No models found"
                description="You haven't added any models yet, or filtering yielded no results."
                icon={Layers}
                action={
                    <Button onClick={openCreate} className="bg-[var(--chat-accent)] text-white hover:bg-[var(--chat-accent-hover)]">Add Model</Button>
                }
             />
          ) : (
            <Table>
                <TableHeader>
                    <TableRow>
                        <TableHead>Model Name</TableHead>
                        <TableHead>Provider</TableHead>
                        <TableHead>Type</TableHead>
                        <TableHead>Context / Cost</TableHead>
                        <TableHead>Status</TableHead>
                        <TableHead className="text-right">Actions</TableHead>
                    </TableRow>
                </TableHeader>
                <TableBody>
                    {models.map((model) => (
                        <TableRow key={model.id}>
                            <TableCell className="font-medium text-[var(--chat-text-primary)]">
                                {model.name}
                                <div className="text-xs text-[var(--chat-text-tertiary)] font-normal font-mono mt-1">{model.model}</div>
                            </TableCell>
                            <TableCell className="text-[var(--chat-text-secondary)]">
                                {providerMap.get(model.provider_id) ?? "Unknown provider"}
                            </TableCell>
                            <TableCell>
                                <span className="inline-flex items-center rounded-md bg-[var(--chat-surface-hover)] px-2 py-1 text-xs font-medium text-[var(--chat-text-secondary)] ring-1 ring-inset ring-[var(--chat-border)]">
                                    {model.model_type}
                                </span>
                            </TableCell>
                            <TableCell className="text-[var(--chat-text-secondary)] text-sm">
                                <div><span className="text-xs text-[var(--chat-text-tertiary)]">Ctx:</span> {model.context_size}</div>
                                <div><span className="text-xs text-[var(--chat-text-tertiary)]">Cost:</span> In {model.input_cost} / Out {model.output_cost}</div>
                                {model.embedding_dimension && <div><span className="text-xs text-[var(--chat-text-tertiary)]">Dim:</span> {model.embedding_dimension}</div>}
                            </TableCell>
                            <TableCell>
                                <Badge variant={model.is_active ? "secondary" : "outline"} className={model.is_active ? "bg-emerald-500/10 text-emerald-500 border-emerald-500/20" : ""}>
                                    {model.is_active ? "Active" : "Inactive"}
                                </Badge>
                            </TableCell>
                            <TableCell className="text-right">
                                <div className="flex justify-end gap-2">
                                    <Button
                                        variant="outline"
                                        size="sm"
                                        onClick={() => openEdit(model)}
                                        className="h-8 bg-transparent border-[var(--chat-border)] text-[var(--chat-text-secondary)] hover:text-[var(--chat-text-primary)] hover:bg-[var(--chat-surface-hover)]"
                                    >
                                        Edit
                                    </Button>
                                    <Button
                                        variant="destructive"
                                        size="sm"
                                        onClick={() => setDeleteTarget(model)}
                                        className="h-8 bg-transparent border-destructive/30 text-destructive hover:bg-destructive hover:text-destructive-foreground"
                                    >
                                        Delete
                                    </Button>
                                </div>
                            </TableCell>
                        </TableRow>
                    ))}
                </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <ModelFormModal
        open={formOpen}
        onOpenChange={setFormOpen}
        isEditing={Boolean(editing)}
        providers={providers}
        formValues={formValues}
        setFormValues={setFormValues}
        modelValidation={modelValidation}
        formLoading={formLoading}
        onSubmit={handleSubmit}
      />

      <ConfirmationDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
        title="Delete model"
        description="This action removes the model and cannot be undone."
        confirmText="Delete"
        variant="destructive"
        onConfirm={handleDelete}
        loading={formLoading}
      />
    </div>
  );
}

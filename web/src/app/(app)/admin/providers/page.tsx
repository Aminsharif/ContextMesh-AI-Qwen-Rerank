"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ConfirmationDialog } from "@/components/ui/confirmation-dialog";
import { llmProvidersApi } from "@/lib/api";
import { toast } from "sonner";
import { PageHeader } from "@/components/ui/page-header";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/data-table";
import { SkeletonTable } from "@/components/ui/skeleton-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ProviderFormModal } from "@/components/admin/providers/ProviderFormModal";
import { Shield, Plus } from "lucide-react";

type Provider = {
  id: string;
  name: string;
  type: string;
  base_url?: string | null;
  api_key?: string | null;
  is_active?: boolean | null;
};

type ApiKeyValidationStatus = "idle" | "validating" | "valid" | "invalid";

export default function ProvidersPage() {
  const [providers, setProviders] = useState<Provider[]>([]);
  const [providerOptions, setProviderOptions] = useState<string[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  
  // Modal State
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<Provider | null>(null);
  const [formValues, setFormValues] = useState({
    name: "",
    type: "",
    base_url: "",
    api_key: "",
    is_active: true,
  });
  
  const [apiKeyValidation, setApiKeyValidation] = useState<{
    status: ApiKeyValidationStatus;
    message: string;
  }>({ status: "idle", message: "" });
  const apiKeyValidationId = useRef(0);
  const [formLoading, setFormLoading] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<Provider | null>(null);

  // Data Loading
  const loadProviders = useCallback(async () => {
    setIsLoading(true);
    try {
      const payload = await llmProvidersApi.list({ limit: 100 });
      const items = Array.isArray(payload.data) ? payload.data : [];
      setProviders(items as Provider[]);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to load providers.");
    } finally {
      setIsLoading(false);
    }
  }, []);

  const loadProviderOptions = useCallback(async () => {
    try {
      const payload = await llmProvidersApi.options();
      const items = Array.isArray(payload) ? payload : [];
      setProviderOptions(items);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to load provider options.");
    }
  }, []);

  useEffect(() => {
    loadProviders();
    loadProviderOptions();
  }, [loadProviders, loadProviderOptions]);

  // Form Handlers
  const openCreate = () => {
    setEditing(null);
    setFormValues({
      name: "",
      type: "cloud",
      base_url: "",
      api_key: "",
      is_active: true,
    });
    setApiKeyValidation({ status: "idle", message: "" });
    setFormOpen(true);
  };

  const openEdit = (provider: Provider) => {
    setEditing(provider);
    setFormValues({
      name: provider.name ?? "",
      type: provider.type ?? "",
      base_url: provider.base_url ?? "",
      api_key: provider.api_key ?? "",
      is_active: provider.is_active ?? true,
    });
    setApiKeyValidation({ status: "idle", message: "" });
    setFormOpen(true);
  };

  // Validation Debounce
  useEffect(() => {
    const trimmedName = formValues.name.trim();
    const trimmedApiKey = formValues.api_key.trim();
    const baseUrl = formValues.base_url.trim();
    if (!trimmedName || trimmedName.toLowerCase() === "ollama") {
      setApiKeyValidation({ status: "idle", message: "" });
      return;
    }
    if (!trimmedApiKey) {
      setApiKeyValidation({ status: "idle", message: "" });
      return;
    }
    const currentId = ++apiKeyValidationId.current;
    const timer = window.setTimeout(async () => {
      setApiKeyValidation({ status: "validating", message: "Validating API key..." });
      try {
        const result = (await llmProvidersApi.validate({
          name: trimmedName,
          api_key: trimmedApiKey,
          base_url: baseUrl || null,
        })) as { valid?: boolean; message?: string };
        if (apiKeyValidationId.current !== currentId) return;
        const isValid = Boolean(result?.valid);
        setApiKeyValidation({
          status: isValid ? "valid" : "invalid",
          message: result?.message || (isValid ? "API key is valid." : "API key is invalid."),
        });
      } catch (error) {
        if (apiKeyValidationId.current !== currentId) return;
        setApiKeyValidation({
          status: "invalid",
          message: error instanceof Error ? error.message : "API key validation failed.",
        });
      }
    }, 700);
    return () => window.clearTimeout(timer);
  }, [formValues.api_key, formValues.base_url, formValues.name]);

  const handleSubmit = async () => {
    const trimmedName = formValues.name.trim();
    const trimmedType = formValues.type.trim();
    const trimmedApiKey = formValues.api_key.trim();
    if (!trimmedName || !trimmedType) {
      toast.error("Name and type are required.");
      return;
    }
    if (trimmedName.toLowerCase() !== "ollama" && !trimmedApiKey) {
      toast.error("API key is required for this provider.");
      return;
    }
    if (trimmedName.toLowerCase() !== "ollama") {
      if (apiKeyValidation.status === "validating") {
        toast.error("API key validation is in progress.");
        return;
      }
      if (apiKeyValidation.status !== "valid") {
        toast.error("API key must be validated.");
        return;
      }
    }
    
    setFormLoading(true);
    const payload = {
      name: trimmedName,
      type: trimmedType,
      base_url: formValues.base_url.trim() || null,
      api_key: trimmedApiKey || null,
      is_active: formValues.is_active,
    };
    try {
      if (editing) {
        await llmProvidersApi.update(editing.id, payload);
        toast.success("Provider updated.");
      } else {
        await llmProvidersApi.create(payload);
        toast.success("Provider created.");
      }
      setFormOpen(false);
      setEditing(null);
      await loadProviders();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to save provider.");
    } finally {
      setFormLoading(false);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setFormLoading(true);
    try {
      await llmProvidersApi.delete(deleteTarget.id);
      toast.success("Provider deleted.");
      setDeleteTarget(null);
      await loadProviders();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to delete provider.");
    } finally {
      setFormLoading(false);
    }
  };

  return (
    <div className="space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      <PageHeader 
        heading="LLM Providers" 
        subheading="Providers"
        description="Manage LLM provider credentials and connectivity."
      >
        <Button variant="default" className="w-full sm:w-auto bg-[var(--chat-accent)] text-white hover:bg-[var(--chat-accent-hover)] gap-2" onClick={openCreate}>
          <Plus className="h-4 w-4" /> Add Provider
        </Button>
      </PageHeader>
      
      <Card className="rounded-2xl border-[var(--chat-border)] bg-[var(--chat-surface)] shadow-none">
        <CardContent className="space-y-4 p-4 sm:p-6">
          {isLoading ? (
             <SkeletonTable rows={3} columns={5} />
          ) : providers.length === 0 ? (
             <EmptyState
                title="No providers found"
                description="You haven't configured any providers yet."
                icon={Shield}
                action={
                    <Button onClick={openCreate} className="bg-[var(--chat-accent)] text-white hover:bg-[var(--chat-accent-hover)] gap-2">
                        <Plus className="h-4 w-4" /> Add Provider
                    </Button>
                }
             />
          ) : (
            <Table>
                <TableHeader>
                    <TableRow>
                        <TableHead>Provider Name</TableHead>
                        <TableHead>Type</TableHead>
                        <TableHead>Base URL</TableHead>
                        <TableHead>Status</TableHead>
                        <TableHead className="text-right">Actions</TableHead>
                    </TableRow>
                </TableHeader>
                <TableBody>
                    {providers.map((provider) => (
                        <TableRow key={provider.id}>
                            <TableCell className="font-medium text-[var(--chat-text-primary)]">
                                {provider.name}
                            </TableCell>
                            <TableCell>
                                <span className="inline-flex items-center rounded-md bg-[var(--chat-surface-hover)] px-2 py-1 text-xs font-medium text-[var(--chat-text-secondary)] ring-1 ring-inset ring-[var(--chat-border)] capitalize">
                                    {provider.type}
                                </span>
                            </TableCell>
                            <TableCell className="text-[var(--chat-text-secondary)] font-mono text-xs">
                                {provider.base_url || "default"}
                            </TableCell>
                            <TableCell>
                                <Badge variant={provider.is_active ? "secondary" : "outline"} className={provider.is_active ? "bg-emerald-500/10 text-emerald-500 border-emerald-500/20" : ""}>
                                    {provider.is_active ? "Active" : "Inactive"}
                                </Badge>
                            </TableCell>
                            <TableCell className="text-right">
                                <div className="flex justify-end gap-2">
                                    <Button
                                        variant="outline"
                                        size="sm"
                                        onClick={() => openEdit(provider)}
                                        className="h-8 bg-transparent border-[var(--chat-border)] text-[var(--chat-text-secondary)] hover:text-[var(--chat-text-primary)] hover:bg-[var(--chat-surface-hover)]"
                                    >
                                        Edit
                                    </Button>
                                    <Button
                                        variant="destructive"
                                        size="sm"
                                        onClick={() => setDeleteTarget(provider)}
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

      <ProviderFormModal
        open={formOpen}
        onOpenChange={setFormOpen}
        isEditing={Boolean(editing)}
        providerOptions={providerOptions}
        formValues={formValues}
        setFormValues={setFormValues}
        apiKeyValidation={apiKeyValidation}
        formLoading={formLoading}
        onSubmit={handleSubmit}
      />

      <ConfirmationDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
        title="Delete provider"
        description="This action removes the provider and cannot be undone."
        confirmText="Delete"
        variant="destructive"
        onConfirm={handleDelete}
        loading={formLoading}
      />
    </div>
  );
}

"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmationDialog } from "@/components/ui/confirmation-dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { llmModelsApi, llmProvidersApi, llmSettingsApi } from "@/lib/api";
import { toast } from "sonner";
import { PageHeader } from "@/components/ui/page-header";

type LLMSetting = {
  id: string;
  temperature: number;
  max_tokens: number;
  chunk_size: number;
  chunk_overlap: number;
  model_config?: Record<string, unknown> | null;
};

type Provider = {
  id: string;
  name: string;
};

type LLMModel = {
  id: string;
  provider_id: string;
  name: string;
  model: string;
  is_active?: boolean | null;
};

export default function SettingsPage() {
  const [settings, setSettings] = useState<LLMSetting[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [chatModels, setChatModels] = useState<LLMModel[]>([]);
  const [embeddingModels, setEmbeddingModels] = useState<LLMModel[]>([]);
  const [rerankerModels, setRerankerModels] = useState<LLMModel[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [formValues, setFormValues] = useState({
    temperature: "0.2",
    max_tokens: "1024",
    chunk_size: "800",
    chunk_overlap: "120",
    chat_provider_id: "",
    chat_model_id: "",
    embedding_provider_id: "",
    embedding_model_id: "",
    reranker_provider_id: "",
    reranker_model_id: "",
  });
  const [formLoading, setFormLoading] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<LLMSetting | null>(null);
  const activeSetting = settings[0] ?? null;
  const lastSettingId = useRef<string | null>(null);

  const modelConfigFromSetting = (setting: LLMSetting) => {
    if (!setting.model_config || Array.isArray(setting.model_config)) {
      return {};
    }
    return setting.model_config;
  };

  const chatModelsByProvider = useMemo(() => {
    return chatModels.filter(
      (model) => model.provider_id === formValues.chat_provider_id,
    );
  }, [chatModels, formValues.chat_provider_id]);

  const embeddingModelsByProvider = useMemo(() => {
    return embeddingModels.filter(
      (model) => model.provider_id === formValues.embedding_provider_id,
    );
  }, [embeddingModels, formValues.embedding_provider_id]);

  const rerankerModelsByProvider = useMemo(() => {
    return rerankerModels.filter(
      (model) => model.provider_id === formValues.reranker_provider_id,
    );
  }, [rerankerModels, formValues.reranker_provider_id]);

  const chatProviderIds = useMemo(() => {
    return new Set(chatModels.map((model) => model.provider_id));
  }, [chatModels]);

  const chatProviders = useMemo(() => {
    return providers.filter((provider) => chatProviderIds.has(provider.id));
  }, [providers, chatProviderIds]);

  const rerankerProviderIds = useMemo(() => {
    return new Set(rerankerModels.map((model) => model.provider_id));
  }, [rerankerModels]);

  const rerankerProviders = useMemo(() => {
    return providers.filter((provider) => rerankerProviderIds.has(provider.id));
  }, [providers, rerankerProviderIds]);

  const loadSettings = useCallback(async () => {
    setIsLoading(true);
    try {
      const payload = await llmSettingsApi.list({ limit: 100 });
      const items = Array.isArray(payload.data) ? payload.data : [];
      setSettings(items as LLMSetting[]);
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Failed to load settings.",
      );
    } finally {
      setIsLoading(false);
    }
  }, []);

  const loadProviders = useCallback(async () => {
    try {
      const payload = await llmProvidersApi.list({ limit: 200 });
      const items = Array.isArray(payload.data) ? payload.data : [];
      setProviders(items as Provider[]);
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Failed to load providers.",
      );
    }
  }, []);

  const loadModels = useCallback(async () => {
    try {
      const [chatPayload, embeddingPayload, rerankerPayload] = await Promise.all([
        llmModelsApi.list({ limit: 200, model_type: "chat" }),
        llmModelsApi.list({ limit: 200, model_type: "embedding" }),
        llmModelsApi.list({ limit: 200, model_type: "reranker" }),
      ]);
      const chatItems = Array.isArray(chatPayload.data) ? chatPayload.data : [];
      const embeddingItems = Array.isArray(embeddingPayload.data)
        ? embeddingPayload.data
        : [];
      const rerankerItems = Array.isArray(rerankerPayload.data) ? rerankerPayload.data : [];
      setChatModels(chatItems as LLMModel[]);
      setEmbeddingModels(embeddingItems as LLMModel[]);
      setRerankerModels(rerankerItems as LLMModel[]);
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Failed to load models.",
      );
    }
  }, []);

  useEffect(() => {
    loadSettings();
    loadProviders();
    loadModels();
  }, [loadSettings, loadProviders, loadModels]);

  useEffect(() => {
    if (activeSetting && lastSettingId.current !== activeSetting.id) {
      const config = modelConfigFromSetting(activeSetting);
      setFormValues({
        temperature: String(activeSetting.temperature ?? 0.2),
        max_tokens: String(activeSetting.max_tokens ?? 1024),
        chunk_size: String(activeSetting.chunk_size ?? 800),
        chunk_overlap: String(activeSetting.chunk_overlap ?? 120),
        chat_provider_id:
          typeof config.chat_provider_id === "string"
            ? config.chat_provider_id
            : "",
        chat_model_id:
          typeof config.chat_model_id === "string" ? config.chat_model_id : "",
        embedding_provider_id:
          typeof config.embedding_provider_id === "string"
            ? config.embedding_provider_id
            : "",
        embedding_model_id:
          typeof config.embedding_model_id === "string"
            ? config.embedding_model_id
            : "",
        reranker_provider_id:
          typeof config.reranker_provider_id === "string"
            ? config.reranker_provider_id
            : "",
        reranker_model_id:
          typeof config.reranker_model_id === "string"
            ? config.reranker_model_id
            : "",
      });
      lastSettingId.current = activeSetting.id;
      return;
    }

    if (!activeSetting && lastSettingId.current !== null) {
      lastSettingId.current = null;
    }

    if (!activeSetting && lastSettingId.current === null) {
      const defaultChatProviderId = chatProviders[0]?.id ?? "";
      const defaultChatModelId =
        chatModels.find((model) => model.provider_id === defaultChatProviderId)
          ?.id ?? "";
      const defaultEmbeddingProviderId = providers[0]?.id ?? "";
      const defaultEmbeddingModelId =
        embeddingModels.find(
          (model) => model.provider_id === defaultEmbeddingProviderId,
        )?.id ?? "";
      const defaultRerankerProviderId = rerankerProviders[0]?.id ?? "";
      const defaultRerankerModelId =
        rerankerModels.find(
          (model) => model.provider_id === defaultRerankerProviderId,
        )?.id ?? "";
      setFormValues({
        temperature: "0.2",
        max_tokens: "1024",
        chunk_size: "500",
        chunk_overlap: "100",
        chat_provider_id: defaultChatProviderId,
        chat_model_id: defaultChatModelId,
        embedding_provider_id: defaultEmbeddingProviderId,
        embedding_model_id: defaultEmbeddingModelId,
        reranker_provider_id: defaultRerankerProviderId,
        reranker_model_id: defaultRerankerModelId,
      });
    }
  }, [
    activeSetting,
    chatModels,
    chatProviders,
    embeddingModels,
    providers,
    rerankerModels,
    rerankerProviders,
  ]);

  const handleSubmit = async () => {
    const temperature = Number(formValues.temperature);
    const maxTokens = Number(formValues.max_tokens);
    const chunkSize = Number(formValues.chunk_size);
    const chunkOverlap = Number(formValues.chunk_overlap);
    if (
      Number.isNaN(temperature) ||
      Number.isNaN(maxTokens) ||
      Number.isNaN(chunkSize) ||
      Number.isNaN(chunkOverlap)
    ) {
      toast.error("Please enter valid numeric values.");
      return;
    }
    const nextConfig: Record<string, unknown> = {};
    if (formValues.chat_provider_id) {
      nextConfig.chat_provider_id = formValues.chat_provider_id;
    } else {
      delete nextConfig.chat_provider_id;
    }
    if (formValues.chat_model_id) {
      nextConfig.chat_model_id = formValues.chat_model_id;
    } else {
      delete nextConfig.chat_model_id;
    }
    if (formValues.embedding_provider_id) {
      nextConfig.embedding_provider_id = formValues.embedding_provider_id;
    } else {
      delete nextConfig.embedding_provider_id;
    }
    if (formValues.embedding_model_id) {
      nextConfig.embedding_model_id = formValues.embedding_model_id;
    } else {
      delete nextConfig.embedding_model_id;
    }
    if (formValues.reranker_provider_id) {
      nextConfig.reranker_provider_id = formValues.reranker_provider_id;
    } else {
      delete nextConfig.reranker_provider_id;
    }
    if (formValues.reranker_model_id) {
      nextConfig.reranker_model_id = formValues.reranker_model_id;
    } else {
      delete nextConfig.reranker_model_id;
    }
    setFormLoading(true);
    const payload = {
      temperature,
      max_tokens: maxTokens,
      chunk_size: chunkSize,
      chunk_overlap: chunkOverlap,
      model_config: Object.keys(nextConfig).length ? nextConfig : null,
    };
    try {
      const targetSetting = activeSetting;
      if (targetSetting) {
        await llmSettingsApi.update(targetSetting.id, payload);
        toast.success("Settings updated.");
      } else {
        await llmSettingsApi.create(payload);
        toast.success("Settings created.");
      }
      await loadSettings();
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Failed to save settings.",
      );
    } finally {
      setFormLoading(false);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setFormLoading(true);
    try {
      await llmSettingsApi.delete(deleteTarget.id);
      toast.success("Settings deleted.");
      setDeleteTarget(null);
      await loadSettings();
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Failed to delete settings.",
      );
    } finally {
      setFormLoading(false);
    }
  };

  return (
    <div className="space-y-6 sm:space-y-8 animate-in fade-in duration-500">
      <PageHeader 
        heading="LLM Defaults" 
        subheading="Settings"
        description="Configure default temperature, chunking, and token limits for LLM usage."
      >
        <Button variant="default" size="lg" className="w-full sm:w-auto bg-[var(--chat-accent)] text-white hover:bg-[var(--chat-accent-hover)]" onClick={handleSubmit}>
          {formLoading ? "Saving..." : "Save Settings"}
        </Button>
      </PageHeader>
      <Card className="rounded-2xl" style={{ backgroundColor: "var(--chat-surface)", border: "1px solid var(--chat-border)" }}>
        <CardContent className="space-y-6 p-4 sm:p-6">
          {isLoading ? (
            <p className="text-sm text-[var(--chat-text-tertiary)]">Loading settings...</p>
          ) : null}
          <div className="grid grid-cols-1 gap-3 sm:gap-4 lg:grid-cols-2">
            <div className="space-y-2">
              <Label>Chat provider</Label>
              <Select
                value={formValues.chat_provider_id}
                onValueChange={(value) =>
                  setFormValues((prev) => ({
                    ...prev,
                    chat_provider_id: value,
                    chat_model_id:
                      chatModels.find((model) => model.provider_id === value)?.id ??
                      "",
                  }))
                }
              >
                <SelectTrigger className="w-full">
                  <SelectValue placeholder="Select provider" />
                </SelectTrigger>
                <SelectContent>
                  {chatProviders.map((provider) => (
                    <SelectItem
                      key={provider.id}
                      value={provider.id}
                      className="max-w-[280px] truncate sm:max-w-none"
                    >
                      {provider.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label>Chat model</Label>
              <Select
                value={formValues.chat_model_id}
                onValueChange={(value) =>
                  setFormValues((prev) => ({
                    ...prev,
                    chat_model_id: value,
                  }))
                }
              >
                <SelectTrigger className="w-full">
                  <SelectValue placeholder="Select model" />
                </SelectTrigger>
                <SelectContent>
                  {chatModelsByProvider.map((model) => (
                    <SelectItem
                      key={model.id}
                      value={model.id}
                      className="max-w-[280px] truncate sm:max-w-none"
                    >
                      {model.name} ({model.model})
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label>Embedding provider</Label>
              <Select
                value={formValues.embedding_provider_id}
                onValueChange={(value) =>
                  setFormValues((prev) => ({
                    ...prev,
                    embedding_provider_id: value,
                    embedding_model_id:
                      embeddingModels.find(
                        (model) => model.provider_id === value,
                      )?.id ?? "",
                  }))
                }
              >
                <SelectTrigger className="w-full">
                  <SelectValue placeholder="Select provider" />
                </SelectTrigger>
                <SelectContent>
                  {providers.map((provider) => (
                    <SelectItem
                      key={provider.id}
                      value={provider.id}
                      className="max-w-[280px] truncate sm:max-w-none"
                    >
                      {provider.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label>Embedding model</Label>
              <Select
                value={formValues.embedding_model_id}
                onValueChange={(value) =>
                  setFormValues((prev) => ({
                    ...prev,
                    embedding_model_id: value,
                  }))
                }
              >
                <SelectTrigger className="w-full">
                  <SelectValue placeholder="Select model" />
                </SelectTrigger>
                <SelectContent>
                  {embeddingModelsByProvider.map((model) => (
                    <SelectItem
                      key={model.id}
                      value={model.id}
                      className="max-w-[280px] truncate sm:max-w-none"
                    >
                      {model.name} ({model.model})
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label>Reranker provider</Label>
              <Select
                value={formValues.reranker_provider_id}
                onValueChange={(value) =>
                  setFormValues((prev) => ({
                    ...prev,
                    reranker_provider_id: value,
                    reranker_model_id:
                      rerankerModels.find((model) => model.provider_id === value)
                        ?.id ?? "",
                  }))
                }
              >
                <SelectTrigger className="w-full">
                  <SelectValue placeholder="Select provider (optional)" />
                </SelectTrigger>
                <SelectContent>
                  {rerankerProviders.map((provider) => (
                    <SelectItem
                      key={provider.id}
                      value={provider.id}
                      className="max-w-[280px] truncate sm:max-w-none"
                    >
                      {provider.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label>Reranker model</Label>
              <Select
                value={formValues.reranker_model_id}
                onValueChange={(value) =>
                  setFormValues((prev) => ({
                    ...prev,
                    reranker_model_id: value,
                  }))
                }
              >
                <SelectTrigger className="w-full">
                  <SelectValue placeholder="Select model (optional)" />
                </SelectTrigger>
                <SelectContent>
                  {rerankerModelsByProvider.map((model) => (
                    <SelectItem
                      key={model.id}
                      value={model.id}
                      className="max-w-[280px] truncate sm:max-w-none"
                    >
                      {model.name} ({model.model})
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="temperature">Temperature</Label>
              <Input
                id="temperature"
                type="number"
                className="w-full"
                value={formValues.temperature}
                onChange={(event) =>
                  setFormValues((prev) => ({
                    ...prev,
                    temperature: event.target.value,
                  }))
                }
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="maxTokens">Max tokens</Label>
              <Input
                id="maxTokens"
                type="number"
                className="w-full"
                value={formValues.max_tokens}
                onChange={(event) =>
                  setFormValues((prev) => ({
                    ...prev,
                    max_tokens: event.target.value,
                  }))
                }
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="chunkSize">Chunk size</Label>
              <Input
                id="chunkSize"
                type="number"
                className="w-full"
                value={formValues.chunk_size}
                onChange={(event) =>
                  setFormValues((prev) => ({
                    ...prev,
                    chunk_size: event.target.value,
                  }))
                }
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="chunkOverlap">Chunk overlap</Label>
              <Input
                id="chunkOverlap"
                type="number"
                className="w-full"
                value={formValues.chunk_overlap}
                onChange={(event) =>
                  setFormValues((prev) => ({
                    ...prev,
                    chunk_overlap: event.target.value,
                  }))
                }
              />
            </div>
          </div>
          {/* <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            {activeSetting ? (
              <Button
                variant="destructive"
                className="w-full sm:w-auto"
                onClick={() => setDeleteTarget(activeSetting)}
                disabled={formLoading}
              >
                Delete Settings
              </Button>
            ) : null}
          </div> */}
        </CardContent>
      </Card>
      <ConfirmationDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
        title="Delete settings"
        description="This action removes the settings and cannot be undone."
        confirmText="Delete"
        variant="destructive"
        onConfirm={handleDelete}
        loading={formLoading}
      />
    </div>
  );
}

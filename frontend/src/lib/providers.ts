import { apiRequest } from "@/lib/api";

export interface QuotaSnapshot {
  remaining_fraction: number | null;
  reason?: string | null;
  requests_last_minute?: number;
  measured_tokens_last_minute?: number;
  forecast_exhaustion_s?: number | null;
}
export interface ProviderModelHealth {
  model_id: string;
  breaker: string;
  quota: QuotaSnapshot;
  latency_ewma_ms: number | null;
  latency_p50_ms: number | null;
  latency_p95_ms: number | null;
  samples: number;
  ok: number;
  errors: number;
  last_error?: Record<string, unknown> | null;
}
export interface ProviderHealth {
  provider: string;
  status: string;
  reason: string | null;
  last_success?: string | null;
  model_count?: number;
  discovery_fresh: boolean;
  catalog_breaker: string;
  breaker: string;
  quota: QuotaSnapshot;
  models: ProviderModelHealth[];
  fallback_only: boolean;
  health_basis: string;
  http_status?: number | null;
}
export interface CatalogModel {
  id: string;
  provider: string;
  model_id: string;
  available: boolean;
  enabled: boolean;
  capabilities: string[];
  context_window: number | null;
  price_in_per_mtok: number | null;
  price_out_per_mtok: number | null;
  price_source?: string | null;
  fallback_only: boolean;
  tier?: "small" | "medium" | "large" | null;
  family?: string | null;
  limits?: { rpm?: number | null; tpm?: number | null; rpd?: number | null };
  discovered_at?: string | null;
  admin_overrides?: string[];
}
export interface ModelPatch {
  enabled?: boolean;
  tier?: "small" | "medium" | "large" | null;
  family?: string | null;
  capabilities?: string[];
  price_in_per_mtok?: number | null;
  price_out_per_mtok?: number | null;
  price_source?: string;
  limits?: { rpm?: number | null; tpm?: number | null; rpd?: number | null };
}
export const getProviderHealth = (key: string, signal?: AbortSignal) =>
  apiRequest<ProviderHealth[]>("/v1/providers/health", { key, signal });
export async function getCatalogModels(
  key: string,
  signal?: AbortSignal,
): Promise<{ items: CatalogModel[]; reason: string | null }> {
  const items: CatalogModel[] = [];
  let offset = 0;
  let reason: string | null;
  for (;;) {
    const page = await apiRequest<{
      items: CatalogModel[];
      total: number;
      reason: string | null;
    }>(`/v1/models?offset=${offset}&limit=200`, { key, signal });
    items.push(...page.items);
    reason = page.reason;
    offset += page.items.length;
    if (!page.items.length || offset >= page.total) break;
  }
  return { items, reason };
}
export const getModelDetail = (key: string, id: string, signal?: AbortSignal) =>
  apiRequest<CatalogModel>(`/v1/models/${encodeURIComponent(id)}`, {
    key,
    signal,
  });
export const patchModel = (key: string, id: string, patch: ModelPatch) =>
  apiRequest<CatalogModel>(`/v1/models/${encodeURIComponent(id)}`, {
    method: "PATCH",
    key,
    body: patch,
  });
export const refreshModels = (key: string) =>
  apiRequest<ProviderHealth[]>("/v1/admin/models/refresh", {
    method: "POST",
    key,
  });
export const resetProvider = (key: string, name: string) =>
  apiRequest<ProviderHealth[]>(
    `/v1/admin/providers/${encodeURIComponent(name)}/reset`,
    { method: "POST", key },
  );

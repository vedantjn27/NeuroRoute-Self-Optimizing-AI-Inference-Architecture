import { apiRequest } from "@/lib/api";

export interface RuntimeSnapshot {
  rss_bytes: number | null;
  open_connections: number | null;
  inflight_requests: number;
  running_jobs: number;
  event_loop_lag_ms: number | null;
  uptime_seconds: number;
  memory_pressure: boolean;
  jobs_paused: boolean;
  memory_soft_limit_mb: number;
  memory_resume_mb: number;
}
export interface VersionedSettings {
  key: string;
  version: number;
  value: Record<string, unknown>;
}
export interface KeyCreated {
  key_id: string;
  tenant_id: string;
  name: string;
  role: "admin" | "user";
  api_key: string;
}
export interface KeyUsage {
  key_id: string;
  days: number;
  requests: number;
  tokens_in: number;
  tokens_out: number;
  usage_complete_requests: number;
  cost_usd_eq: number;
  cost_sample_count: number;
  cost_label: string;
  retention_limited: boolean;
}
export interface StorageStats {
  collections: number | null;
  objects: number | null;
  data_bytes: number | null;
  storage_bytes: number | null;
  index_bytes: number | null;
}
export interface TelemetryStatus {
  service: string;
  configured: boolean;
  delivery_counts: Record<string, number>;
  source_of_truth: string;
}
export interface ChaosRecord {
  provider: string;
  mode: string;
  expires_at?: string;
  latency_ms?: number;
}

export const getAdminRuntime = (key: string, signal?: AbortSignal) =>
  apiRequest<RuntimeSnapshot>("/v1/admin/runtime", { key, signal });
export const getRuntimeSettings = (key: string, signal?: AbortSignal) =>
  apiRequest<VersionedSettings>("/v1/admin/settings", { key, signal });
export const updateRuntimeSettings = (
  key: string,
  version: number,
  value: Record<string, unknown>,
) =>
  apiRequest<VersionedSettings>("/v1/admin/settings", {
    method: "PUT",
    key,
    body: { version, value },
  });
export const getProviderSettings = (key: string, signal?: AbortSignal) =>
  apiRequest<VersionedSettings>("/v1/admin/providers/settings", {
    key,
    signal,
  });
export const updateProviderSettings = (
  key: string,
  version: number,
  value: Record<string, unknown>,
) =>
  apiRequest<VersionedSettings>("/v1/admin/providers/settings", {
    method: "PUT",
    key,
    body: { version, value },
  });
export const getKnowledgeSettings = (key: string, signal?: AbortSignal) =>
  apiRequest<VersionedSettings>("/v1/kb/admin/settings", { key, signal });
export const updateKnowledgeSettings = (
  key: string,
  version: number,
  value: Record<string, unknown>,
) =>
  apiRequest<VersionedSettings>("/v1/kb/admin/settings", {
    method: "PUT",
    key,
    body: { version, value },
  });
export const createApiKey = (
  key: string,
  name: string,
  role: "admin" | "user",
) =>
  apiRequest<KeyCreated>("/v1/admin/api-keys", {
    method: "POST",
    key,
    body: { name, role },
  });
export const revokeApiKey = (key: string, keyId: string) =>
  apiRequest<void>(`/v1/admin/api-keys/${encodeURIComponent(keyId)}`, {
    method: "DELETE",
    key,
  });
export const getApiKeyUsage = (key: string, keyId: string, days: number) =>
  apiRequest<KeyUsage>(
    `/v1/admin/api-keys/${encodeURIComponent(keyId)}/usage?days=${days}`,
    { key },
  );
export const getStorage = (key: string, signal?: AbortSignal) =>
  apiRequest<StorageStats>("/v1/admin/storage", { key, signal });
export const getTelemetry = (key: string, signal?: AbortSignal) =>
  apiRequest<TelemetryStatus>("/v1/admin/telemetry", { key, signal });
export const getChaos = (key: string, signal?: AbortSignal) =>
  apiRequest<{ simulation: true; items: ChaosRecord[] }>("/v1/admin/chaos", {
    key,
    signal,
  });
export const setChaos = (
  key: string,
  provider: string,
  mode: "open" | "latency" | "off",
  duration_minutes: number,
  latency_ms: number,
) =>
  apiRequest<unknown>("/v1/admin/chaos", {
    method: "POST",
    key,
    body: { provider, mode, duration_minutes, latency_ms },
  });
export const clearCache = (
  key: string,
  scope: "semantic" | "query_memory" | "tool" | "all",
) =>
  apiRequest<{ scope: string; deleted: Record<string, number> }>(
    "/v1/admin/cache/clear",
    { method: "POST", key, body: { scope } },
  );
export const retrainCalibration = (key: string) =>
  apiRequest<{ job_id: string; status: string }>(
    "/v1/admin/calibration/retrain",
    { method: "POST", key },
  );

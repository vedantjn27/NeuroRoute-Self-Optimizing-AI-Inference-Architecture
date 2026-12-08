const configuredBase = import.meta.env.VITE_API_BASE_URL?.trim() || "/api";
export const apiBaseUrl = configuredBase.replace(/\/$/, "");

export interface ApiErrorBody {
  error?: { code?: string; message?: string; trace_id?: string | null };
}

export class ApiClientError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string,
    readonly traceId: string | null,
  ) {
    super(message);
    this.name = "ApiClientError";
  }
}

export interface HealthResponse {
  status: "ok";
}

export interface ModelsResponse {
  items: Array<Record<string, unknown>>;
  total: number;
  reason: string | null;
}

export function announceApiError(error: ApiClientError) {
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("neuroroute:api-error", { detail: { message: error.message, code: error.code, traceId: error.traceId } }));
}

export async function errorFromResponse(response: Response, notify = true): Promise<ApiClientError> {
  let body: ApiErrorBody = {};
  try {
    body = (await response.json()) as ApiErrorBody;
  } catch {
    // A proxy or hosting error may not use the API envelope.
  }
  const error = new ApiClientError(
    body.error?.message || `Request failed (${response.status}).`,
    response.status,
    body.error?.code || "http_error",
    body.error?.trace_id || null,
  );
  if (notify) announceApiError(error);
  return error;
}

export async function apiRequest<T>(
  path: `/${string}`,
  options: { method?: string; key?: string; body?: unknown; signal?: AbortSignal } = {},
): Promise<T> {
  const headers = new Headers({ Accept: "application/json" });
  if (options.key) headers.set("Authorization", `Bearer ${options.key}`);
  if (options.body !== undefined) headers.set("Content-Type", "application/json");
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl}${path}`, {
      method: options.method ?? "GET",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
      cache: "no-store",
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    const failure = new ApiClientError("Could not reach the NeuroRoute API.", 0, "network_error", null);
    if (path !== "/health" && path !== "/ready") announceApiError(failure);
    throw failure;
  }
  if (!response.ok) {
    throw await errorFromResponse(response, path !== "/health" && path !== "/ready");
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const getHealth = (signal?: AbortSignal) =>
  apiRequest<HealthResponse>("/health", { signal });

export const getReadiness = (signal?: AbortSignal) =>
  apiRequest<{ status: "ready" }>("/ready", { signal });

export const verifyUserKey = (key: string, signal?: AbortSignal) =>
  apiRequest<ModelsResponse>("/v1/models?limit=1", { key, signal });

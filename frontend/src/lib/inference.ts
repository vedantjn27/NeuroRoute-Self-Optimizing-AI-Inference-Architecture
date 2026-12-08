import {
  ApiClientError,
  apiBaseUrl,
  apiRequest,
  errorFromResponse,
  type ModelsResponse,
} from "@/lib/api";
import type { PlanVersion } from "@/lib/traces";

export type InputKind = "text" | "image" | "audio";
export type Mode = "eco" | "balanced" | "accuracy" | "realtime";
export type ToolRequest =
  | { name: "calculator"; expression: string }
  | {
      name: "symbolic";
      expression: string;
      action: "solve" | "differentiate" | "integrate" | "simplify";
      variable: string;
    };

export interface RequestPolicy {
  mode?: Mode;
  max_tokens?: number;
  max_total_tokens?: number;
  max_latency_ms?: number;
  max_cost_usd_eq?: number;
  min_confidence?: number;
  abstain_below?: number;
  allow_providers?: string[] | null;
  deny_providers?: string[];
  require_citations?: boolean;
  redact_pii?: boolean;
  device_profile?: {
    battery_pct?: number | null;
    network: "offline" | "poor" | "good";
    thermal: "normal" | "hot";
    local_models: string[];
  };
}

export interface InferenceInput {
  kind: InputKind;
  text: string;
  file?: File | null;
  policy: RequestPolicy;
  stream: boolean;
  temperature?: number;
  model?: { provider: string; model_id: string } | null;
  tool?: ToolRequest | null;
  docIds?: string[];
  searchKnowledge?: boolean;
}

export interface InferenceResult {
  trace_id: string;
  status: "ok" | "cached" | "degraded" | "failed";
  answer: string;
  abstained: boolean;
  reason: string | null;
  partial: boolean;
  low_confidence: boolean | null;
  citations: Array<{
    chunk_id: string;
    doc_id: string;
    source_name?: string;
    score: number | null;
    source_url?: string;
  }>;
  confidence: {
    score: number | null;
    calibrated: boolean;
    reason: string;
    raw_signals?: Record<string, number | null>;
  };
  totals: {
    latency_ms: number | null;
    tokens_in: number | null;
    tokens_out: number | null;
    cost_usd_eq: number | null;
    reported_usage?: Record<"tokens_in" | "tokens_out" | "cost_usd_eq", { value: number; reported_calls: number; total_calls: number }>;
    cost_reason: string | null;
    cost_label: string;
    actual_billed_usd: number | null;
    nodes_run: number;
    providers_used: string[];
  };
  stop_reason: string;
  provider: string | null;
  model_id: string | null;
  edge_advice?: { can_run_local: boolean | null; declared_local_models: string[]; reason: string } | null;
}

export interface PlanPreview {
  dry_run: true;
  plan: PlanVersion;
  routing_policy?: {
    mode: Mode;
    weights: { cost: number; latency: number; reliability: number };
    allow_providers: string[] | null;
    deny_providers: string[];
    eligible_candidate_count: number;
  };
  features: Record<string, unknown>;
  estimate: {
    estimated_generation_tokens: number;
    generation_cost_usd_eq: number | null;
    cost_label: string;
    excludes: string[];
  };
  runtime_evidence_pending: boolean;
}

export interface ModelOption {
  id: string;
  provider: string;
  model_id: string;
  available: boolean;
  enabled: boolean;
  capabilities: string[];
  fallback_only: boolean;
}

export interface ProgressEvent {
  event: string;
  data: Record<string, unknown>;
  id?: string;
}

function normalizedMediaType(file: File, kind: "image" | "audio") {
  const extension = file.name.split(".").pop()?.toLowerCase();
  const types: Record<string, string> =
    kind === "image"
      ? {
          png: "image/png",
          jpg: "image/jpeg",
          jpeg: "image/jpeg",
          webp: "image/webp",
        }
      : {
          wav: "audio/wav",
          mp3: "audio/mpeg",
          flac: "audio/flac",
          ogg: "audio/ogg",
          webm: "audio/webm",
          m4a: "audio/mp4",
          mp4: "audio/mp4",
        };
  const type = extension ? types[extension] : undefined;
  if (!type)
    throw new ApiClientError(
      `Unsupported ${kind} format.`,
      0,
      "unsupported_file_type",
      null,
    );
  return type;
}

function createBody(
  input: InferenceInput,
  stream: boolean,
): FormData | Record<string, unknown> {
  if (input.kind === "text") {
    const body: Record<string, unknown> = {
      text: input.text.trim(),
      policy: input.policy,
      stream,
    };
    if (input.temperature !== undefined) body.temperature = input.temperature;
    if (input.model) Object.assign(body, input.model);
    if (input.tool) body.tool = input.tool;
    if (input.docIds?.length) body.doc_ids = input.docIds;
    if (input.searchKnowledge) body.search_knowledge = true;
    return body;
  }
  if (!input.file)
    throw new ApiClientError(
      `Select an ${input.kind} file.`,
      0,
      "missing_media",
      null,
    );
  const form = new FormData();
  const upload = new File([input.file], input.file.name, {
    type: normalizedMediaType(input.file, input.kind),
  });
  form.set(input.kind, upload, upload.name);
  form.set("text", input.text.trim());
  form.set("policy", JSON.stringify(input.policy));
  form.set("stream", String(stream));
  if (input.docIds?.length) form.set("doc_ids", JSON.stringify(input.docIds));
  return form;
}

async function requestWithBody<T>(
  path: "/v1/infer" | "/v1/infer/stream" | "/v1/plan",
  key: string,
  body: FormData | Record<string, unknown>,
  signal?: AbortSignal,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl}${path}`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${key}`,
        Accept: "application/json",
        ...(body instanceof FormData
          ? {}
          : { "Content-Type": "application/json" }),
      },
      body: body instanceof FormData ? body : JSON.stringify(body),
      signal,
      cache: "no-store",
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError")
      throw error;
    throw new ApiClientError(
      "Could not reach the NeuroRoute API.",
      0,
      "network_error",
      null,
    );
  }
  if (!response.ok) throw await errorFromResponse(response);
  return (await response.json()) as T;
}

export async function listTextModels(
  key: string,
  signal?: AbortSignal,
): Promise<ModelOption[]> {
  const items: ModelOption[] = [];
  let offset = 0;
  for (;;) {
    const page = await apiRequest<ModelsResponse>(
      `/v1/models?offset=${offset}&limit=200`,
      { key, signal },
    );
    for (const record of page.items) {
      if (
        typeof record.id !== "string" ||
        typeof record.provider !== "string" ||
        typeof record.model_id !== "string"
      )
        continue;
      const capabilities = Array.isArray(record.capabilities)
        ? record.capabilities.filter(
            (item): item is string => typeof item === "string",
          )
        : [];
      items.push({
        id: record.id,
        provider: record.provider,
        model_id: record.model_id,
        available: record.available === true,
        enabled: record.enabled === true,
        capabilities,
        fallback_only: record.fallback_only === true,
      });
    }
    offset += page.items.length;
    if (!page.items.length || offset >= page.total) break;
  }
  return items.filter(
    (model) =>
      model.available &&
      model.enabled &&
      !model.fallback_only &&
      model.capabilities.includes("text"),
  );
}

export function previewInference(
  key: string,
  input: InferenceInput,
  signal?: AbortSignal,
) {
  return requestWithBody<PlanPreview>(
    "/v1/plan",
    key,
    createBody(input, false),
    signal,
  );
}

export function runInference(
  key: string,
  input: InferenceInput,
  signal?: AbortSignal,
) {
  return requestWithBody<InferenceResult>(
    "/v1/infer",
    key,
    createBody(input, false),
    signal,
  );
}

export async function streamInference(
  key: string,
  input: InferenceInput,
  onEvent: (event: ProgressEvent) => void,
  signal?: AbortSignal,
): Promise<InferenceResult> {
  const body = createBody(input, true);
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl}/v1/infer/stream`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${key}`,
        Accept: "text/event-stream",
        ...(body instanceof FormData
          ? {}
          : { "Content-Type": "application/json" }),
      },
      body: body instanceof FormData ? body : JSON.stringify(body),
      signal,
      cache: "no-store",
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError")
      throw error;
    throw new ApiClientError(
      "Could not reach the NeuroRoute API.",
      0,
      "network_error",
      null,
    );
  }
  if (!response.ok) throw await errorFromResponse(response);
  if (!response.body)
    throw new ApiClientError(
      "The browser could not read the event stream.",
      0,
      "stream_unavailable",
      null,
    );

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let result: InferenceResult | null = null;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      buffer = buffer.replace(/\r\n/g, "\n");
      let end = buffer.indexOf("\n\n");
      while (end !== -1) {
        const block = buffer.slice(0, end);
        buffer = buffer.slice(end + 2);
        const lines = block.split("\n");
        const event =
          lines
            .find((line) => line.startsWith("event:"))
            ?.slice(6)
            .trim() ?? "message";
        const id = lines
          .find((line) => line.startsWith("id:"))
          ?.slice(3)
          .trim();
        const data = lines
          .filter((line) => line.startsWith("data:"))
          .map((line) => line.slice(5).trimStart())
          .join("\n");
        if (data) {
          let parsed: Record<string, unknown>;
          try {
            parsed = JSON.parse(data) as Record<string, unknown>;
          } catch {
            throw new ApiClientError(
              "The backend sent an invalid event.",
              0,
              "invalid_stream_event",
              null,
            );
          }
          onEvent({ event, data: parsed, id });
          if (event === "done") result = parsed as unknown as InferenceResult;
          if (event === "error")
            throw new ApiClientError(
              typeof parsed.message === "string"
                ? parsed.message
                : "Inference failed.",
              0,
              typeof parsed.code === "string" ? parsed.code : "stream_error",
              typeof parsed.trace_id === "string" ? parsed.trace_id : null,
            );
        }
        end = buffer.indexOf("\n\n");
      }
      if (done) break;
    }
  } finally {
    reader.releaseLock();
  }
  if (!result)
    throw new ApiClientError(
      "The stream ended before a final result arrived.",
      0,
      "stream_incomplete",
      null,
    );
  return result;
}

export function submitFeedback(
  key: string,
  traceId: string,
  rating: "up" | "down",
  comment?: string,
) {
  return apiRequest<{
    trace_id: string;
    rating: "up" | "down";
    reward_applied: boolean;
  }>("/v1/feedback", {
    method: "POST",
    key,
    body: { trace_id: traceId, rating, comment: comment?.trim() || null },
  });
}

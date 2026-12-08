import { apiRequest } from "@/lib/api";
import type { InferenceResult, RequestPolicy } from "@/lib/inference";

export interface PlanNode {
  node_id: string;
  type: string;
  dependencies: string[];
  candidates?: Array<{ provider: string; model_id: string; score?: number; latency_ms?: number; estimate_source?: "measured" | "prior"; reasons?: string[] }>;
  reason?: string | null;
}

export interface PlanVersion {
  version: number;
  nodes: PlanNode[];
  edges: [string, string][];
  output_node: string;
  created_by?: string;
  reason?: string | null;
  decisions?: Array<Record<string, unknown>>;
}

export interface TraceNode {
  node_id: string;
  type: string;
  attempt?: number;
  provider?: string | null;
  model_id?: string | null;
  status: string;
  latency_ms?: number | null;
  tokens_in?: number | null;
  tokens_out?: number | null;
  cost_usd_eq?: number | null;
  output_preview?: string | null;
  error?: { code?: string; http_status?: number | null } | null;
}

export interface TraceRecord {
  trace_id: string;
  request_label?: string;
  created_at: string;
  status: string;
  kind?: string;
  origin?: { type?: string; source_trace_id?: string } | null;
  input?: {
    modalities?: string[];
    text_preview?: string;
    text_length?: number;
    has_image?: boolean;
    has_audio?: boolean;
  };
  nodes?: TraceNode[];
  plan_versions?: PlanVersion[];
  output?: {
    text?: string | null;
    abstained?: boolean;
    reason?: string | null;
    partial?: boolean;
    citations?: Array<{ chunk_id: string; doc_id: string; source_name?: string; source_url?: string }>;
  };
  confidence?: { score?: number | null; calibrated?: boolean; reason?: string };
  totals?: {
    latency_ms?: number | null;
    tokens_in?: number | null;
    tokens_out?: number | null;
    cost_usd_eq?: number | null;
    cost_label?: string;
  };
  policy?: Record<string, unknown>;
  features?: Record<string, unknown>;
  stop_reason?: string;
  budget?: Record<string, unknown>;
  bandit?: Record<string, unknown>;
  escalations?: Array<Record<string, unknown>>;
}

export interface TraceEvent {
  sequence: number;
  type: string;
  ts: string;
  payload: Record<string, unknown>;
}

export interface CompareResult {
  trace_id?: string;
  mode?: "eco" | "balanced" | "accuracy" | "realtime";
  status: string;
  reason?: string;
  adaptive?: {
    trace_id?: string;
    provider?: string;
    model_id?: string;
    answer?: string;
    quality?: number | null;
    latency_ms?: number | null;
    tokens_in?: number | null;
    tokens_out?: number | null;
    cost_usd_eq?: number | null;
  };
  baseline?: {
    provider?: string;
    model_id?: string;
    answer?: string;
    quality?: number | null;
    latency_ms?: number | null;
    tokens_in?: number | null;
    tokens_out?: number | null;
    cost_usd_eq?: number | null;
  };
  verdict?: { winner?: string; rationale?: string };
  quality_delta?: number | null;
}

export const listTraces = (
  key: string,
  offset = 0,
  status = "",
  signal?: AbortSignal,
  limit = 4,
) =>
  apiRequest<{
    items: TraceRecord[];
    offset: number;
    next_offset: number | null;
  }>(
    `/v1/traces?offset=${offset}&limit=${limit}${status ? `&status=${encodeURIComponent(status)}` : ""}`,
    { key, signal },
  );

export const getTrace = (key: string, id: string, signal?: AbortSignal) =>
  apiRequest<TraceRecord>(`/v1/traces/${encodeURIComponent(id)}`, {
    key,
    signal,
  });

export const listTraceEvents = (
  key: string,
  id: string,
  after = 0,
  signal?: AbortSignal,
) =>
  apiRequest<{ items: TraceEvent[]; last_sequence: number }>(
    `/v1/traces/${encodeURIComponent(id)}/events?after=${after}&limit=100`,
    { key, signal },
  );

export const replayTrace = (key: string, id: string, policy?: RequestPolicy) =>
  apiRequest<InferenceResult>(`/v1/traces/${encodeURIComponent(id)}/replay`, {
    method: "POST",
    key,
    body: policy ? { policy } : {},
  });

export const compareText = (key: string, text: string, policy: RequestPolicy) =>
  apiRequest<CompareResult>("/v1/compare", {
    method: "POST",
    key,
    body: { text, policy },
  });

export function graphLayers(plan: PlanVersion): PlanNode[][] {
  const nodes = new Map(plan.nodes.map((node) => [node.node_id, node]));
  const depth = new Map<string, number>();
  const visiting = new Set<string>();
  function visit(id: string): number {
    if (depth.has(id)) return depth.get(id)!;
    if (visiting.has(id)) return 0;
    visiting.add(id);
    const node = nodes.get(id);
    const value = node
      ? Math.max(
          0,
          ...node.dependencies
            .filter((dep) => nodes.has(dep))
            .map((dep) => visit(dep) + 1),
        )
      : 0;
    visiting.delete(id);
    depth.set(id, value);
    return value;
  }
  for (const node of plan.nodes) visit(node.node_id);
  const layers: PlanNode[][] = [];
  for (const node of plan.nodes) {
    const level = depth.get(node.node_id) ?? 0;
    (layers[level] ??= []).push(node);
  }
  return layers;
}

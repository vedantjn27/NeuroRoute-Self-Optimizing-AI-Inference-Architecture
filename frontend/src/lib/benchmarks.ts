import {
  ApiClientError,
  apiBaseUrl,
  apiRequest,
  errorFromResponse,
} from "@/lib/api";
import type { Mode } from "@/lib/inference";
import type { SavingsMetric } from "@/lib/analytics";

export interface BenchmarkItemInput {
  text: string;
  expected?: string | null;
  category: string;
}
export interface HuggingFaceSource {
  dataset: string;
  config: string;
  split: string;
  text_column: string;
  expected_column?: string | null;
  category_column?: string | null;
  offset: number;
  count: number;
}
export interface BenchmarkRun {
  run_id: string;
  source: Record<string, unknown>;
  modes: Mode[];
  judge_strategy: string;
  status: "queued" | "running" | "paused" | "completed" | string;
  created_at: string;
  updated_at: string;
  progress: number;
  total: number;
  attempts: number;
}
export interface BenchmarkOutcome {
  status: "judged" | "unjudged" | string;
  reason?: string;
  scoring?: string | null;
  adaptive_trace_id?: string;
  adaptive?: {
    provider?: string;
    model_id?: string;
    quality?: number | null;
    latency_ms?: number | null;
    cost_usd_eq?: number | null;
    answer?: string;
  };
  baseline?: {
    provider?: string;
    model_id?: string;
    quality?: number | null;
    latency_ms?: number | null;
    cost_usd_eq?: number | null;
    answer?: string;
  };
  quality_delta?: number | null;
}
export interface BenchmarkResultItem {
  item_id: string;
  ordinal: number;
  mode: Mode;
  category: string;
  status: string;
  completed_at?: string;
  result?: BenchmarkOutcome;
}
export interface BenchmarkSummaryGroup {
  total: number;
  judged: number;
  unjudged: number;
  adaptive_mean_quality: number | null;
  baseline_mean_quality: number | null;
  quality_retained_pct: number | null;
  paired_metrics: Record<string, SavingsMetric>;
}
export interface BenchmarkSummary extends BenchmarkSummaryGroup {
  cost_label: string;
  latency_basis: string;
  categories: Record<string, BenchmarkSummaryGroup>;
}
export interface BenchmarkDetail extends BenchmarkRun {
  summary: BenchmarkSummary;
  items: BenchmarkResultItem[];
  next_offset: number | null;
}

export const listBenchmarks = (key: string, signal?: AbortSignal) =>
  apiRequest<{ items: BenchmarkRun[] }>("/v1/benchmarks?limit=50", {
    key,
    signal,
  });
export const getBenchmark = (
  key: string,
  runId: string,
  offset = 0,
  signal?: AbortSignal,
) =>
  apiRequest<BenchmarkDetail>(
    `/v1/benchmarks/${encodeURIComponent(runId)}?offset=${offset}&limit=50`,
    { key, signal },
  );
export const createBenchmark = (
  key: string,
  body: {
    items?: BenchmarkItemInput[];
    huggingface?: HuggingFaceSource;
    modes: Mode[];
    judge_strategy: "auto" | "ground_truth" | "independent";
  },
) => apiRequest<BenchmarkRun>("/v1/benchmarks", { method: "POST", key, body });
export const changeBenchmarkState = (
  key: string,
  runId: string,
  action: "pause" | "resume",
) =>
  apiRequest<BenchmarkRun>(
    `/v1/benchmarks/${encodeURIComponent(runId)}/${action}`,
    { method: "POST", key },
  );

export async function uploadBenchmark(
  key: string,
  file: File,
  modes: Mode[],
  signal?: AbortSignal,
) {
  const extension = file.name.split(".").pop()?.toLowerCase();
  if (extension !== "jsonl" && extension !== "ndjson")
    throw new ApiClientError(
      "Choose a JSONL or NDJSON text file.",
      0,
      "unsupported_benchmark_file",
      null,
    );
  const form = new FormData();
  form.set(
    "file",
    new File([file], file.name, { type: "application/x-ndjson" }),
  );
  form.set("modes", modes.join(","));
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl}/v1/benchmarks/upload`, {
      method: "POST",
      headers: { Authorization: `Bearer ${key}`, Accept: "application/json" },
      body: form,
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
  return (await response.json()) as BenchmarkRun;
}

export function validHuggingFaceDataset(value: string) {
  return /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(value);
}

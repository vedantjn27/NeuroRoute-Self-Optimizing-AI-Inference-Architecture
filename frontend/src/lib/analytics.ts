import { apiRequest } from "@/lib/api";

export type AnalyticsMetric =
  | "requests"
  | "cache_hits"
  | "latency_ms"
  | "cost_usd_eq"
  | "tokens_in"
  | "tokens_out";
export type AnalyticsDays = 7 | 30 | 90;

export interface Distribution {
  mean: number | null;
  p50: number | null;
  p95: number | null;
  samples: number;
}
export interface AnalyticsOverview {
  requests: number;
  completed: number;
  status_counts: Record<string, number>;
  latency_ms: Distribution;
  tokens_in: number;
  tokens_out: number;
  token_usage_complete: boolean;
  equivalent_cost_usd: number;
  cost_sample_count: number;
  cost_complete: boolean;
  escalation_rate: number | null;
  cache_hit_rate: number | null;
  sample_truncated: boolean;
}
export interface AnalyticsSeries {
  metric: AnalyticsMetric;
  interval: "hour" | "day";
  items: Array<{ bucket: string; value: number; samples: number }>;
  sample_truncated: boolean;
}
export interface ModelAnalytics {
  items: Array<{
    provider: string;
    model_id: string;
    calls: number;
    usage_share: number | null;
    latency_ms: Distribution;
    error_rate: number;
    measured_tokens: number;
    unknown_usage_calls: number;
  }>;
  model_calls: number;
  sample_truncated: boolean;
  quota_consumed: null;
  quota_reason: string;
}
export interface BanditAnalytics {
  items: Array<{
    arm_id: string;
    provider: string | null;
    model_id: string | null;
    pulls: number;
    labeled: number;
    mean_observed_quality: number | null;
    feedback_labeled: number;
    estimated_reward: number | null;
  }>;
  pulls: number;
  sample_truncated: boolean;
  exploration_share: number | null;
  exploration_samples: number;
  exploration_reason: string | null;
}
export interface CalibrationAnalytics {
  bins: Array<{
    lower: number;
    upper: number;
    samples: number;
    mean_confidence: number | null;
    observed_positive_rate: number | null;
  }>;
  ece: number | null;
  sample_size: number;
  calibrated_samples: number;
  uncalibrated_samples: number;
  calibrator_versions: string[];
  label_source: string;
  sample_truncated: boolean;
  reason: string | null;
}
export interface SavingsMetric {
  mean: number | null;
  ci95: [number, number] | null;
  samples: number;
  reason: string | null;
  ci_crosses_zero?: boolean;
}
export interface SavingsAnalytics {
  paired_samples: number;
  joint_wins: number;
  eligible_shadow_jobs: number;
  by_mode: Array<{
    mode: "eco" | "balanced" | "accuracy" | "realtime";
    comparisons: number;
    quality_scored: number;
    joint_wins: number;
    quality_delta: number | null;
    latency_saved_ms: number | null;
    cost_saved_usd_eq: number | null;
  }>;
  recent_comparisons: Array<{
    label: string;
    mode: "eco" | "balanced" | "accuracy" | "realtime" | null;
    created_at: string;
    status: string;
    reason: string | null;
    adaptive_model: string | null;
    baseline_model: string | null;
    quality_delta: number | null;
    latency_saved_ms: number | null;
    cost_saved_usd_eq: number | null;
  }>;
  metrics: Record<string, SavingsMetric>;
  cost_label: string;
  latency_basis: string;
  shadow_judge_overhead_included: boolean;
  job_status_counts: Record<string, number>;
  sample_truncated: boolean;
}
export interface PathwaysAnalytics {
  items: Array<{ shape: string; count: number }>;
  sample_size: number;
  other_shapes: number;
  sample_truncated: boolean;
}

const endpoint = <T>(
  key: string,
  path: string,
  days: AnalyticsDays,
  signal?: AbortSignal,
) => apiRequest<T>(`/v1/analytics/${path}?days=${days}`, { key, signal });

export const getAnalyticsOverview = (
  key: string,
  days: AnalyticsDays,
  signal?: AbortSignal,
) => endpoint<AnalyticsOverview>(key, "overview", days, signal);
export const getModelAnalytics = (
  key: string,
  days: AnalyticsDays,
  signal?: AbortSignal,
) => endpoint<ModelAnalytics>(key, "models", days, signal);
export const getBanditAnalytics = (
  key: string,
  days: AnalyticsDays,
  signal?: AbortSignal,
) => endpoint<BanditAnalytics>(key, "bandit", days, signal);
export const getCalibrationAnalytics = (
  key: string,
  days: AnalyticsDays,
  signal?: AbortSignal,
) => endpoint<CalibrationAnalytics>(key, "calibration", days, signal);
export const getSavingsAnalytics = (
  key: string,
  days: AnalyticsDays,
  signal?: AbortSignal,
) => endpoint<SavingsAnalytics>(key, "savings", days, signal);
export const getPathwaysAnalytics = (
  key: string,
  days: AnalyticsDays,
  signal?: AbortSignal,
) => endpoint<PathwaysAnalytics>(key, "pathways", days, signal);
export const getAnalyticsSeries = (
  key: string,
  days: AnalyticsDays,
  metric: AnalyticsMetric,
  interval: "hour" | "day",
  signal?: AbortSignal,
) =>
  apiRequest<AnalyticsSeries>(
    `/v1/analytics/timeseries?days=${days}&metric=${metric}&interval=${interval}`,
    { key, signal },
  );

export function displayMeasuredSum(
  value: number,
  complete: boolean,
  samples: number,
  unit = "",
) {
  if (!samples) return "Unknown";
  if (!complete && value === 0) return "Unknown";
  return `${value.toLocaleString(undefined, { maximumFractionDigits: 6 })}${unit}`;
}

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, ArrowRight, BarChart3, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { Button } from "@/components/ui/button";
import {
  displayMeasuredSum,
  getAnalyticsOverview,
  getAnalyticsSeries,
  getBanditAnalytics,
  getCalibrationAnalytics,
  getModelAnalytics,
  getPathwaysAnalytics,
  getSavingsAnalytics,
  type AnalyticsDays,
  type AnalyticsMetric,
  type SavingsMetric,
} from "@/lib/analytics";
import { ApiClientError } from "@/lib/api";
import { useSession } from "@/lib/session";

import "@/analytics.css";

const metrics: Array<{ value: AnalyticsMetric; label: string; unit: string }> =
  [
    { value: "requests", label: "Requests", unit: "" },
    { value: "cache_hits", label: "Cache hits", unit: "" },
    { value: "latency_ms", label: "Mean latency", unit: " ms" },
    { value: "cost_usd_eq", label: "Equivalent cost", unit: " USD" },
    { value: "tokens_in", label: "Input tokens", unit: "" },
    { value: "tokens_out", label: "Output tokens", unit: "" },
  ];

function number(value: number | null | undefined, digits = 0) {
  return value == null || !Number.isFinite(value)
    ? "Unknown"
    : value.toLocaleString(undefined, { maximumFractionDigits: digits });
}
function percent(value: number | null | undefined) {
  return value == null || !Number.isFinite(value)
    ? "Unknown"
    : `${(value * 100).toFixed(1)}%`;
}
function comparisonReason(reason: string | null) {
  switch (reason) {
    case "baseline_incomplete":
      return "Large model answer was incomplete";
    case "adaptive_incomplete":
      return "NeuroRoute answer was incomplete";
    case "invalid_or_inconsistent_judge_verdict":
      return "Quality check could not be scored";
    case "independent_judge_or_quota_unavailable":
    case "independent_judge_unavailable":
      return "Independent quality check unavailable";
    default:
      return "Quality check unavailable";
  }
}
function comparisonDifference(
  value: number | null,
  metric: "quality" | "latency" | "cost",
) {
  const label = metric === "quality" ? "Quality score" : metric === "latency" ? "Latency" : "Reference cost";
  if (value == null) return `${label} unavailable`;
  if (value === 0) return `${label} tied`;
  const winner = value > 0 ? "NeuroRoute" : "Fixed Pipeline";
  const amount = number(Math.abs(value), metric === "cost" ? 6 : 1);
  if (metric === "quality") return `${winner} scored ${amount} points higher`;
  if (metric === "latency") return `${winner} was ${amount} ms faster`;
  return `${winner} had ${amount} USD lower reference cost`;
}
function errorText(error: unknown) {
  return error instanceof ApiClientError
    ? error.message
    : "Analytics could not be loaded.";
}
function PanelState({
  pending,
  error,
  empty,
  children,
}: {
  pending: boolean;
  error: unknown;
  empty: boolean;
  children: React.ReactNode;
}) {
  if (pending)
    return (
      <p className="analytics-muted" role="status">
        Loading measured data…
      </p>
    );
  if (error)
    return (
      <p className="analytics-error" role="alert">
        {errorText(error)}
      </p>
    );
  if (empty)
    return (
      <p className="analytics-muted">No measured data in this window yet.</p>
    );
  return <>{children}</>;
}
function SampleNote({ truncated }: { truncated?: boolean }) {
  return truncated ? (
    <p className="analytics-sample-note">
      This period has more activity than the displayed sample covers.
    </p>
  ) : null;
}
function intervalText(
  metric: SavingsMetric | undefined,
  unit: string,
  digits: number,
) {
  if (!metric || metric.mean == null) return "No measured pair yet";
  const mean = `${number(metric.mean, digits)}${unit}`;
  if (!metric.ci95) return mean;
  return `${mean} · 95% interval ${number(metric.ci95[0], digits)} to ${number(metric.ci95[1], digits)}${unit}`;
}

const stepNames: Record<string, string> = { generate: "Answer", retrieve: "Knowledge search", stt: "Speech to text", vision_describe: "Image understanding", tool_calc: "Calculation", tool_sympy: "Symbolic math", verify_llm: "Verification", cache_lookup: "Cache lookup", fuse: "Combine answers" };
function routeSteps(shape: string) {
  const nodes = new Map(shape.split(" | ").map((part) => {
    const [name = "", dependencies = ""] = part.split("<-");
    return [name, dependencies ? dependencies.split(",").filter(Boolean) : []] as const;
  }));
  const ordered: string[] = [];
  const visited = new Set<string>();
  const visit = (name: string) => {
    if (visited.has(name)) return;
    visited.add(name);
    for (const dependency of nodes.get(name) ?? []) if (nodes.has(dependency)) visit(dependency);
    ordered.push(stepNames[name] ?? name.replaceAll("_", " "));
  };
  for (const name of nodes.keys()) visit(name);
  return ordered;
}

export function AnalyticsPage() {
  const { key } = useSession();
  const client = useQueryClient();
  const [days, setDays] = useState<AnalyticsDays>(30);
  const [metric, setMetric] = useState<AnalyticsMetric>("requests");
  const [interval, setInterval] = useState<"hour" | "day">("day");
  const [comparisonView, setComparisonView] = useState<"modes" | "recent">("modes");
  const active = Boolean(key);
  const overview = useQuery({
    queryKey: ["analytics", key, "overview", days],
    queryFn: ({ signal }) => getAnalyticsOverview(key!, days, signal),
    enabled: active,
  });
  const series = useQuery({
    queryKey: ["analytics", key, "series", days, metric, interval],
    queryFn: ({ signal }) =>
      getAnalyticsSeries(key!, days, metric, interval, signal),
    enabled: active,
  });
  const models = useQuery({
    queryKey: ["analytics", key, "models", days],
    queryFn: ({ signal }) => getModelAnalytics(key!, days, signal),
    enabled: active,
  });
  const bandit = useQuery({
    queryKey: ["analytics", key, "bandit", days],
    queryFn: ({ signal }) => getBanditAnalytics(key!, days, signal),
    enabled: active,
  });
  const calibration = useQuery({
    queryKey: ["analytics", key, "calibration", days],
    queryFn: ({ signal }) => getCalibrationAnalytics(key!, days, signal),
    enabled: active,
  });
  const savings = useQuery({
    queryKey: ["analytics", key, "savings", days],
    queryFn: ({ signal }) => getSavingsAnalytics(key!, days, signal),
    enabled: active,
  });
  const pathways = useQuery({
    queryKey: ["analytics", key, "pathways", days],
    queryFn: ({ signal }) => getPathwaysAnalytics(key!, days, signal),
    enabled: active,
  });

  if (!key)
    return (
      <div className="analytics-gate">
        <span className="analytics-kicker">MEASURED ANALYTICS</span>
        <h1>Connect to see your data.</h1>
        <p>
          Analytics are scoped to the tenant behind your NeuroRoute API key.
        </p>
        <Button asChild>
          <Link to="/app/connect">
            Connect API key <ArrowRight size={16} />
          </Link>
        </Button>
      </div>
    );

  const summary = overview.data;
  const selected = metrics.find((item) => item.value === metric)!;
  const chartRows =
    series.data?.items.map((item) => ({
      ...item,
      label: item.bucket.replace("T", " ").replace(":00:00Z", " UTC"),
    })) ?? [];
  const calibratedBins =
    calibration.data?.bins
      .filter((item) => item.samples > 0)
      .map((item) => ({
        label: `${Math.round(item.lower * 100)}–${Math.round(item.upper * 100)}%`,
        confidence:
          item.mean_confidence == null ? null : item.mean_confidence * 100,
        observed:
          item.observed_positive_rate == null
            ? null
            : item.observed_positive_rate * 100,
        samples: item.samples,
      })) ?? [];

  return (
    <div className="analytics-page">
      <header className="analytics-heading">
        <div>
          <span className="analytics-kicker">MEASURED ANALYTICS</span>
          <h1>Signals, not guesses.</h1>
          <p>
            Charts reflect your recorded activity. Missing measurements and
            limited samples stay visible.
          </p>
        </div>
        <div className="analytics-heading-actions">
          <label htmlFor="analytics-days">Window</label>
          <select
            id="analytics-days"
            value={days}
            onChange={(event) =>
              setDays(Number(event.target.value) as AnalyticsDays)
            }
          >
            <option value={7}>7 days</option>
            <option value={30}>30 days</option>
            <option value={90}>90 days</option>
          </select>
          <Button
            variant="secondary"
            type="button"
            onClick={() =>
              void client.invalidateQueries({ queryKey: ["analytics", key] })
            }
          >
            <RefreshCw size={16} /> Refresh
          </Button>
        </div>
      </header>
      <section className="analytics-panel" aria-labelledby="overview-title">
        <div className="analytics-panel-head">
          <div>
            <span className="analytics-kicker">REQUEST WINDOW</span>
            <h2 id="overview-title">Overview</h2>
          </div>
          <Activity size={19} />
        </div>
        <PanelState
          pending={overview.isPending}
          error={overview.error}
          empty={!summary}
        >
          {summary && (
            <>
              <div className="analytics-stats">
                <div>
                  <span>Requests</span>
                  <strong>{number(summary.requests)}</strong>
                  <small>{number(summary.completed)} completed</small>
                </div>
                <div>
                  <span>Latency p50 / p95</span>
                  <strong>
                    {number(summary.latency_ms.p50)} /{" "}
                    {number(summary.latency_ms.p95)} ms
                  </strong>
                  <small>
                    {number(summary.latency_ms.samples)} measured requests
                  </small>
                </div>
                <div>
                  <span>Input / output tokens</span>
                  <strong>
                    {displayMeasuredSum(
                      summary.tokens_in,
                      summary.token_usage_complete,
                      summary.requests,
                    )}{" "}
                    /{" "}
                    {displayMeasuredSum(
                      summary.tokens_out,
                      summary.token_usage_complete,
                      summary.requests,
                    )}
                  </strong>
                  {summary.token_usage_complete && <small>Measured across all requests</small>}
                </div>
                <div>
                  <span>Equivalent reference cost</span>
                  <strong>
                    {displayMeasuredSum(
                      summary.equivalent_cost_usd,
                      summary.cost_complete,
                      summary.cost_sample_count,
                      " USD",
                    )}
                  </strong>
                  <small>
                    {number(summary.cost_sample_count)} priced requests · not
                    billed spend
                  </small>
                </div>
              </div>
              <div className="analytics-rate-row">
                <span>
                  Cache hit rate{" "}
                  <strong>{percent(summary.cache_hit_rate)}</strong>
                </span>
                <span>
                  Escalation rate{" "}
                  <strong>{percent(summary.escalation_rate)}</strong>
                </span>
                <span>
                  Statuses{" "}
                  <strong>
                    {Object.entries(summary.status_counts)
                      .map(([name, count]) => `${name} ${count}`)
                      .join(" · ") || "None"}
                  </strong>
                </span>
              </div>
              <SampleNote truncated={summary.sample_truncated} />
            </>
          )}
        </PanelState>
      </section>
      <section className="analytics-panel" aria-labelledby="series-title">
        <div className="analytics-panel-head">
          <div>
            <span className="analytics-kicker">OBSERVED OVER TIME</span>
            <h2 id="series-title">Trend</h2>
          </div>
          <BarChart3 size={19} />
        </div>
        <div className="analytics-chart-controls">
          <label htmlFor="analytics-metric">Metric</label>
          <select
            id="analytics-metric"
            value={metric}
            onChange={(event) =>
              setMetric(event.target.value as AnalyticsMetric)
            }
          >
            {metrics.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
          <label htmlFor="analytics-interval">Bucket</label>
          <select
            id="analytics-interval"
            value={interval}
            onChange={(event) =>
              setInterval(event.target.value as "hour" | "day")
            }
          >
            <option value="day">Day</option>
            <option value="hour">Hour</option>
          </select>
        </div>
        <PanelState
          pending={series.isPending}
          error={series.error}
          empty={chartRows.length === 0}
        >
          <div
            className="analytics-chart"
            role="img"
            aria-label={`${selected.label} by ${interval}`}
          >
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart
                data={chartRows}
                margin={{ top: 10, right: 15, left: 0, bottom: 5 }}
              >
                <defs>
                  <linearGradient
                    id="analytics-fill"
                    x1="0"
                    y1="0"
                    x2="0"
                    y2="1"
                  >
                    <stop offset="0%" stopColor="#ad79ff" stopOpacity={0.55} />
                    <stop
                      offset="100%"
                      stopColor="#ad79ff"
                      stopOpacity={0.03}
                    />
                  </linearGradient>
                </defs>
                <CartesianGrid
                  stroke="#523967"
                  strokeDasharray="3 5"
                  vertical={false}
                />
                <XAxis
                  dataKey="label"
                  tick={{ fill: "#bdb0ce", fontSize: 11 }}
                  minTickGap={35}
                />
                <YAxis tick={{ fill: "#bdb0ce", fontSize: 11 }} width={58} />
                <Tooltip
                  contentStyle={{
                    background: "#1e1130",
                    border: "1px solid #8665a7",
                    borderRadius: 10,
                    color: "#f7efff",
                  }}
                  formatter={(value) => [
                    `${number(Number(value), metric === "cost_usd_eq" ? 6 : 2)}${selected.unit}`,
                    selected.label,
                  ]}
                />
                <Area
                  type="monotone"
                  dataKey="value"
                  name={selected.label}
                  stroke="#c894ff"
                  strokeWidth={2.5}
                  fill="url(#analytics-fill)"
                  connectNulls={false}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
          <p className="analytics-muted">
            Buckets include only available measurements. Latency is a mean of
            measured requests; cost uses equivalent reference pricing.
          </p>
          <SampleNote truncated={series.data?.sample_truncated} />
        </PanelState>
      </section>
      <div className="analytics-grid">
        <section className="analytics-panel" aria-labelledby="model-title">
          <div className="analytics-panel-head">
            <div>
              <span className="analytics-kicker">MODEL ROUTING</span>
              <h2 id="model-title">Model calls</h2>
            </div>
          </div>
          <PanelState
            pending={models.isPending}
            error={models.error}
            empty={!models.data?.items.length}
          >
            <div
              className="analytics-chart analytics-small-chart"
              role="img"
              aria-label="Calls by provider and model"
            >
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={models.data?.items
                    .slice()
                    .sort((a, b) => b.calls - a.calls)
                    .slice(0, 12)
                    .map((item) => ({
                      name: item.model_id.length > 18 ? `${item.model_id.slice(0, 17)}…` : item.model_id,
                      fullName: `${item.provider} / ${item.model_id}`,
                      calls: item.calls,
                    }))}
                  layout="vertical"
                  margin={{ left: 0, right: 15 }}
                >
                  <CartesianGrid
                    stroke="#523967"
                    strokeDasharray="3 5"
                    horizontal={false}
                  />
                  <XAxis
                    type="number"
                    tick={{ fill: "#bdb0ce", fontSize: 11 }}
                  />
                  <YAxis
                    type="category"
                    dataKey="name"
                    width={125}
                    tick={{ fill: "#d3c4e0", fontSize: 10 }}
                  />
                  <Tooltip
                    formatter={(value) => [value, "Calls"]}
                    labelFormatter={(_label, payload) => String(payload?.[0]?.payload?.fullName ?? _label)}
                    contentStyle={{
                      background: "#1e1130",
                      border: "1px solid #8665a7",
                      borderRadius: 10,
                      color: "#f7efff",
                    }}
                  />
                  <Bar dataKey="calls" fill="#aa79f6" radius={[0, 5, 5, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="analytics-table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Provider / model</th>
                    <th>Calls</th>
                    <th>Error rate</th>
                    <th>p95 latency</th>
                    <th>Usage unknown</th>
                  </tr>
                </thead>
                <tbody>
                  {models.data?.items.map((item) => (
                    <tr key={`${item.provider}/${item.model_id}`}>
                      <td>
                        {item.provider} / {item.model_id}
                      </td>
                      <td>{item.calls}</td>
                      <td>{percent(item.error_rate)}</td>
                      <td>{number(item.latency_ms.p95)} ms</td>
                      <td>{item.unknown_usage_calls}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <SampleNote truncated={models.data?.sample_truncated} />
          </PanelState>
        </section>
        <section className="analytics-panel" aria-labelledby="savings-title">
          <div className="analytics-panel-head">
            <div>
              <span className="analytics-kicker">PAIRED EVALUATION</span>
              <h2 id="savings-title">Recorded differences</h2>
            </div>
          </div>
          <PanelState
            pending={savings.isPending}
            error={savings.error}
            empty={!savings.data}
          >
            <p className="analytics-muted">
              {savings.data?.eligible_shadow_jobs ?? 0} recorded comparisons · {savings.data?.paired_samples ?? 0} quality-scored · {savings.data?.joint_wins ?? 0} joint wins
            </p>
            {(savings.data?.paired_samples ?? 0) === 0 ? <p className="analytics-muted">A quality-scored comparison will show measured differences here.</p> : <div className="analytics-savings-list">
              {(
                [
                  ["Quality difference", "quality_delta", "", 3],
                  ["Reference cost saved", "cost_saved_usd_eq", " USD", 6],
                  ["Reference cost saved", "cost_saved_pct", "%", 2],
                  ["Latency saved", "latency_saved_ms", " ms", 1],
                  ["Tokens saved", "tokens_saved", "", 1],
                ] as const
              ).map(([label, id, unit, digits]) => (
                <div key={id}>
                  <span>
                    {label}
                    {id === "cost_saved_pct" ? " (%)" : ""}
                  </span>
                  <strong>
                    {intervalText(savings.data?.metrics[id], unit, digits)}
                  </strong>
                  <small>
                    {savings.data?.metrics[id]?.samples ?? 0} paired samples
                    {savings.data?.metrics[id]?.ci_crosses_zero
                      ? " · interval crosses zero"
                      : ""}
                  </small>
                </div>
              ))}
            </div>}
            <SampleNote truncated={savings.data?.sample_truncated} />
          </PanelState>
        </section>
        <section className="analytics-panel" aria-labelledby="bandit-title">
          <div className="analytics-panel-head">
            <div>
              <span className="analytics-kicker">ROUTING LEARNING</span>
              <h2 id="bandit-title">Bandit decisions</h2>
            </div>
          </div>
          <PanelState
            pending={bandit.isPending}
            error={bandit.error}
            empty={!bandit.data}
          >
            <div className="analytics-mini-stats">
              <span>
                Pulls <strong>{number(bandit.data?.pulls)}</strong>
              </span>
              <span>
                Exploration share{" "}
                <strong>{percent(bandit.data?.exploration_share)}</strong>
              </span>
              <span>
                Exploration observations{" "}
                <strong>{number(bandit.data?.exploration_samples)}</strong>
              </span>
            </div>
            {bandit.data?.items.length ? (
              <div className="analytics-table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Provider / model</th>
                      <th>Pulls</th>
                      <th>Labeled</th>
                      <th>Observed quality</th>
                      <th>Estimated reward</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bandit.data.items.map((item) => (
                      <tr key={item.arm_id}>
                        <td>
                          {item.provider ?? "Unknown"} /{" "}
                          {item.model_id ?? "Unknown"}
                        </td>
                        <td>{item.pulls}</td>
                        <td>{item.labeled}</td>
                        <td>{percent(item.mean_observed_quality)}</td>
                        <td>{number(item.estimated_reward, 3)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="analytics-muted">
                No routing decisions were recorded in this window.
              </p>
            )}
            <SampleNote truncated={bandit.data?.sample_truncated} />
          </PanelState>
        </section>
        <section
          className="analytics-panel"
          aria-labelledby="calibration-title"
        >
          <div className="analytics-panel-head">
            <div>
              <span className="analytics-kicker">USER-LABELED CONFIDENCE</span>
              <h2 id="calibration-title">Calibration</h2>
            </div>
          </div>
          <PanelState
            pending={calibration.isPending}
            error={calibration.error}
            empty={!calibration.data}
          >
            <div className="analytics-mini-stats">
              <span>
                Rated pairs{" "}
                <strong>{number(calibration.data?.sample_size)}</strong>
              </span>
              <span>
                Expected calibration error{" "}
                <strong>{percent(calibration.data?.ece)}</strong>
              </span>
              <span>
                Calibrated / uncalibrated{" "}
                <strong>
                  {number(calibration.data?.calibrated_samples)} /{" "}
                  {number(calibration.data?.uncalibrated_samples)}
                </strong>
              </span>
            </div>
            {calibratedBins.length ? (
              <div
                className="analytics-chart analytics-small-chart"
                role="img"
                aria-label="Mean confidence and observed positive feedback by confidence range"
              >
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart
                    data={calibratedBins}
                    margin={{ top: 10, right: 15, left: 0, bottom: 5 }}
                  >
                    <CartesianGrid stroke="#523967" strokeDasharray="3 5" />
                    <XAxis
                      dataKey="label"
                      tick={{ fill: "#bdb0ce", fontSize: 10 }}
                    />
                    <YAxis
                      domain={[0, 100]}
                      tick={{ fill: "#bdb0ce", fontSize: 11 }}
                      unit="%"
                    />
                    <Tooltip
                      contentStyle={{
                        background: "#1e1130",
                        border: "1px solid #8665a7",
                        borderRadius: 10,
                        color: "#f7efff",
                      }}
                    />
                    <Legend />
                    <Line
                      type="monotone"
                      dataKey="confidence"
                      name="Mean confidence"
                      stroke="#a678f3"
                      strokeWidth={2}
                    />
                    <Line
                      type="monotone"
                      dataKey="observed"
                      name="Positive feedback"
                      stroke="#5de0cf"
                      strokeWidth={2}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            ) : (
              <p className="analytics-muted">
                No rated confidence pairs yet. Feedback from completed requests
                supplies labels.
              </p>
            )}
            <SampleNote truncated={calibration.data?.sample_truncated} />
          </PanelState>
        </section>
      </div>
      <section className="analytics-panel analytics-comparison-panel" aria-labelledby="comparison-details-title">
        <div className="analytics-panel-head">
          <div>
            <span className="analytics-kicker">PAIRED EVALUATION</span>
            <h2 id="comparison-details-title">Comparison results</h2>
          </div>
        </div>
        <div className="analytics-comparison-tabs" role="tablist" aria-label="Comparison results">
          <button type="button" role="tab" id="mode-results-tab" aria-controls="mode-results-panel" aria-selected={comparisonView === "modes"} onClick={() => setComparisonView("modes")}>Results by mode</button>
          <button type="button" role="tab" id="recent-results-tab" aria-controls="recent-results-panel" aria-selected={comparisonView === "recent"} onClick={() => setComparisonView("recent")}>Recent comparisons</button>
        </div>
        <PanelState pending={savings.isPending} error={savings.error} empty={!savings.data}>
          {comparisonView === "modes" ? (
            <div role="tabpanel" id="mode-results-panel" aria-labelledby="mode-results-tab" className="analytics-mode-results">
              <p className="analytics-muted">Recorded averages for each mode. Positive savings favor NeuroRoute; negative savings favor Fixed Pipeline.</p>
              {savings.data?.by_mode.length ? (
                <div className="analytics-mode-grid">
                  {savings.data.by_mode.map((item) => (
                    <article className="analytics-mode-card" key={item.mode}>
                      <div className="analytics-mode-card-head"><h3>{item.mode}</h3><span>{item.comparisons} {item.comparisons === 1 ? "run" : "runs"}</span></div>
                      <p>{item.quality_scored} quality-scored · {item.joint_wins} joint {item.joint_wins === 1 ? "win" : "wins"}</p>
                      <dl>
                        <div><dt>Quality difference</dt><dd>{item.quality_delta == null ? "No scored pair" : `${number(item.quality_delta * 100, 1)} points`}</dd></div>
                        <div><dt>Latency saved</dt><dd>{item.latency_saved_ms == null ? "No scored pair" : `${number(item.latency_saved_ms, 1)} ms`}</dd></div>
                        <div><dt>Reference cost saved</dt><dd>{item.cost_saved_usd_eq == null ? "No scored pair" : `${item.cost_saved_usd_eq.toFixed(6)} USD`}</dd></div>
                      </dl>
                    </article>
                  ))}
                </div>
              ) : <p className="analytics-muted">No mode comparisons have been recorded in this window.</p>}
            </div>
          ) : (
            <div role="tabpanel" id="recent-results-panel" aria-labelledby="recent-results-tab">
              {savings.data?.recent_comparisons.length ? (
                <div className="analytics-comparison-grid">
                  {savings.data.recent_comparisons.map((item, index) => (
                    <article className="analytics-comparison" key={`${item.created_at}-${index}`}>
                      <div className="analytics-comparison-head"><strong>{item.label}</strong><span>{item.status === "judged" ? "Quality scored" : "Not quality-scored"}</span></div>
                      {item.mode && <span className="analytics-comparison-mode">{item.mode} mode</span>}
                      <p>{item.adaptive_model ?? "NeuroRoute"} vs Fixed Pipeline</p>
                      {item.status === "judged" ? <ul>
                        <li>{comparisonDifference(item.quality_delta == null ? null : item.quality_delta * 100, "quality")}</li>
                        <li>{comparisonDifference(item.latency_saved_ms, "latency")}</li>
                        <li>{comparisonDifference(item.cost_saved_usd_eq, "cost")}</li>
                      </ul> : <p>{comparisonReason(item.reason)}</p>}
                    </article>
                  ))}
                </div>
              ) : <p className="analytics-muted">No recent comparisons in this window.</p>}
            </div>
          )}
        </PanelState>
      </section>
      <section className="analytics-panel" aria-labelledby="pathways-title">
        <div className="analytics-panel-head">
          <div>
            <span className="analytics-kicker">ROUTE SHAPES</span>
            <h2 id="pathways-title">Execution pathways</h2>
          </div>
        </div>
        <PanelState
          pending={pathways.isPending}
          error={pathways.error}
          empty={!pathways.data?.items.length}
        >
          <p className="analytics-muted">
            {pathways.data?.sample_size ?? 0} recorded plans in the returned
            window.
          </p>
          <div className="analytics-pathways">
            {pathways.data?.items.map((item) => (
              <div key={item.shape}>
                <div className="analytics-pathway-steps" aria-label={routeSteps(item.shape).join(" then ")}>
                  <span className="analytics-pathway-step">Request</span>
                  {routeSteps(item.shape).map((step, index) => <span className="analytics-pathway-step" key={`${step}-${index}`}>{step}</span>)}
                  <span className="analytics-pathway-step">Result</span>
                </div>
                <strong>{item.count} {item.count === 1 ? "run" : "runs"}</strong>
              </div>
            ))}
          </div>
          <SampleNote truncated={pathways.data?.sample_truncated} />
        </PanelState>
      </section>
    </div>
  );
}

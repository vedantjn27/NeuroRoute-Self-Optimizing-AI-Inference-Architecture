import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  Download,
  GitBranch,
  History,
  LoaderCircle,
  Play,
  RefreshCw,
} from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { GraphViewer } from "@/components/graph-viewer";
import { FormattedAnswer } from "@/components/formatted-answer";
import { ComparisonViewer, type ComparisonSide } from "@/components/comparison-viewer";
import { Button } from "@/components/ui/button";
import { ApiClientError } from "@/lib/api";
import { downloadText } from "@/lib/download";
import type { RequestPolicy } from "@/lib/inference";
import { useSession } from "@/lib/session";
import {
  compareText,
  getTrace,
  listTraceEvents,
  listTraces,
  replayTrace,
  type CompareResult,
  type TraceEvent,
  type TraceRecord,
} from "@/lib/traces";

import "@/traces.css";

function message(error: unknown) {
  return error instanceof ApiClientError
    ? error.message
    : error instanceof Error
      ? error.message
      : "The request could not be completed.";
}

function comparisonIssue(reason?: string) {
  switch (reason) {
    case "baseline_incomplete": return "Fixed Pipeline reached its answer limit before finishing. Its partial answer is shown below.";
    case "large_model_rate_limited": return "The large-model provider is rate limited. Try again after its quota resets.";
    case "large_model_timed_out": return "Fixed Pipeline timed out. Try the comparison again.";
    case "large_model_provider_error": return "The large-model provider could not complete this request. Try again after checking provider health.";
    case "adaptive_incomplete": return "NeuroRoute did not complete its answer, so the large-model comparison was not started.";
    default: return "Fixed Pipeline did not return a complete answer. Try again when it is available.";
  }
}

function date(value?: string) {
  if (!value) return "Unknown time";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? "Unknown time"
    : parsed.toLocaleString();
}

function metric(value: number | null | undefined, unit: string, digits = 0) {
  return value == null || !Number.isFinite(value)
    ? "Unknown"
    : `${value.toFixed(digits)}${unit}`;
}

function identity(trace: TraceRecord) {
  return (
    trace.input?.text_preview?.trim() ||
    trace.request_label ||
    (trace.input?.modalities?.join(" + ") ?? "Text request")
  );
}

function listIdentity(trace: TraceRecord) {
  return trace.request_label || identity(trace);
}

function eventFacts(event: TraceEvent) {
  const payload = event.payload;
  const facts: Array<[string, string]> = [];
  for (const [key, label] of [["provider", "Provider"], ["model_id", "Model"], ["node_id", "Step"], ["type", "Step type"], ["status", "Status"], ["reason", "Reason"], ["stop_reason", "Stop reason"], ["created_by", "Planner"]] as const) {
    if (typeof payload[key] === "string" && payload[key]) facts.push([label, String(payload[key]).replaceAll("_", " ")]);
  }
  for (const [key, label, unit] of [["latency_ms", "Latency", " ms"], ["tokens_in", "Input tokens", ""], ["tokens_out", "Output tokens", ""], ["cost_usd_eq", "Reference cost", " USD"]] as const) {
    if (typeof payload[key] === "number") facts.push([label, metric(payload[key], unit, key === "cost_usd_eq" ? 6 : 0)]);
  }
  if (typeof payload.version === "number") facts.push(["Plan version", String(payload.version)]);
  if (Array.isArray(payload.nodes)) facts.push(["Planned steps", String(payload.nodes.length)]);
  return facts;
}

function ReplayPolicyEditor({ value, onChange, disabled }: { value: RequestPolicy; onChange: (next: RequestPolicy) => void; disabled: boolean }) {
  const device: NonNullable<RequestPolicy["device_profile"]> = { network: "good", thermal: "normal", local_models: [], ...value.device_profile };
  const numbers: Array<{ key: "max_tokens" | "max_total_tokens" | "max_latency_ms" | "max_cost_usd_eq" | "min_confidence" | "abstain_below"; label: string; min: number; max?: number; step: string; hint: string }> = [
    { key: "max_tokens", label: "Maximum output tokens", min: 1, step: "1", hint: "Limit the answer length." },
    { key: "max_total_tokens", label: "Total token budget", min: 1, step: "1", hint: "Maximum tokens across the run." },
    { key: "max_latency_ms", label: "Latency budget (ms)", min: 1, step: "1", hint: "Maximum allowed run time." },
    { key: "max_cost_usd_eq", label: "Reference cost limit (USD)", min: 0, step: "0.000001", hint: "Optional maximum reference cost." },
    { key: "min_confidence", label: "Minimum confidence", min: 0, max: 1, step: "0.01", hint: "Value from 0 to 1." },
    { key: "abstain_below", label: "Abstain below", min: 0, max: 1, step: "0.01", hint: "Optional confidence threshold from 0 to 1." },
  ];
  return <fieldset className="trace-policy-editor" disabled={disabled}>
    <legend>Custom routing settings</legend>
    <div className="trace-policy-grid">
      <label>Routing mode<select value={value.mode ?? ""} onChange={(event) => onChange({ ...value, mode: event.target.value as RequestPolicy["mode"] })}><option value="">Default</option><option value="eco">Eco</option><option value="balanced">Balanced</option><option value="accuracy">Accuracy</option><option value="realtime">Realtime</option></select></label>
      {numbers.map(({ key, label, min, max, step, hint }) => <label key={key}>{label}<input type="number" min={min} max={max} step={step} value={value[key] ?? ""} onChange={(event) => onChange({ ...value, [key]: event.target.value === "" ? undefined : Number(event.target.value) })} aria-description={hint} /><small>{hint}</small></label>)}
      <label>Allowed providers<input type="text" value={value.allow_providers?.join(", ") ?? ""} onChange={(event) => onChange({ ...value, allow_providers: event.target.value.trim() ? event.target.value.split(",").map((item) => item.trim()).filter(Boolean) : null })} /><small>Comma separated; blank allows any provider.</small></label>
      <label>Blocked providers<input type="text" value={value.deny_providers?.join(", ") ?? ""} onChange={(event) => onChange({ ...value, deny_providers: event.target.value.split(",").map((item) => item.trim()).filter(Boolean) })} /><small>Comma separated.</small></label>
    </div>
    <div className="trace-policy-checks"><label><input type="checkbox" checked={Boolean(value.require_citations)} onChange={(event) => onChange({ ...value, require_citations: event.target.checked })} /> Require citations</label><label><input type="checkbox" checked={Boolean(value.redact_pii)} onChange={(event) => onChange({ ...value, redact_pii: event.target.checked })} /> Redact personal data</label></div>
    <details className="trace-device-settings"><summary>Device settings</summary><div className="trace-policy-grid">
      <label>Battery percentage<input type="number" min="0" max="100" step="1" value={device.battery_pct ?? ""} onChange={(event) => onChange({ ...value, device_profile: { ...device, battery_pct: event.target.value === "" ? null : Number(event.target.value) } })} /></label>
      <label>Network<select value={device.network} onChange={(event) => onChange({ ...value, device_profile: { ...device, network: event.target.value as "offline" | "poor" | "good" } })}><option value="good">Good</option><option value="poor">Poor</option><option value="offline">Offline</option></select></label>
      <label>Thermal state<select value={device.thermal} onChange={(event) => onChange({ ...value, device_profile: { ...device, thermal: event.target.value as "normal" | "hot" } })}><option value="normal">Normal</option><option value="hot">Hot</option></select></label>
      <label>Local models<input type="text" value={device.local_models.join(", ")} onChange={(event) => onChange({ ...value, device_profile: { ...device, local_models: event.target.value.split(",").map((item) => item.trim()).filter(Boolean) } })} /><small>Comma separated model names.</small></label>
    </div></details>
  </fieldset>;
}

function recordedSide(trace: TraceRecord, label: string): ComparisonSide {
  const generation = trace.nodes?.find((node) => node.node_id === "generate")
    ?? trace.nodes?.find((node) => node.type === "generate" && !node.node_id.startsWith("estimate"));
  return {
    label,
    provider: generation?.provider,
    model: generation?.model_id,
    latency: trace.totals?.latency_ms,
    tokensIn: trace.totals?.tokens_in,
    tokensOut: trace.totals?.tokens_out,
    cost: trace.totals?.cost_usd_eq,
    answer: trace.output?.text,
  };
}

function SideBySide({
  left,
  right,
}: {
  left: TraceRecord;
  right: TraceRecord;
}) {
  const columns = [left, right];
  return (
    <div className="trace-side-by-side">
      {columns.map((trace, index) => (
        <article
          className="trace-compare-card"
          key={`${trace.trace_id}-${index}`}
        >
          <span className="trace-kicker">
            {index === 0 ? "SOURCE" : "COMPARISON"}
          </span>
          <h3>{trace.origin?.type === "replay" ? "Replay" : "Inference"}</h3>
          <small>{recordedSide(trace, "Run").provider ?? "Provider unavailable"} · {recordedSide(trace, "Run").model ?? "Model unavailable"}</small>
          <p>{identity(trace)}</p>
          <div className="trace-compare-metrics">
            <span>
              Status <strong>{trace.status}</strong>
            </span>
            <span>
              Latency <strong>{metric(trace.totals?.latency_ms, " ms")}</strong>
            </span>
            <span>
              Reference cost{" "}
              <strong>{metric(trace.totals?.cost_usd_eq, " USD", 6)}</strong>
            </span>
            {trace.confidence?.reason !== "not_independently_checked" && <span>
              {trace.confidence?.score == null ? "Independent check" : trace.confidence.calibrated ? "Confidence" : "Confidence index"}{" "}
              <strong>
                {trace.confidence?.score == null ? "Unavailable" : metric(trace.confidence.score * 100, "%", 1)}
              </strong>
            </span>}
            <span>Tokens in / out <strong>{trace.totals?.tokens_in ?? "Unknown"} / {trace.totals?.tokens_out ?? "Unknown"}</strong></span>
          </div>
          {trace.output?.text && (
            <div className="trace-compare-answer"><FormattedAnswer text={trace.output.text} citations={trace.output.citations} /></div>
          )}
        </article>
      ))}
    </div>
  );
}

function LiveCompare({
  keyValue,
  onTrace,
  initialText,
}: {
  keyValue: string;
  onTrace: (id: string) => void;
  initialText: string;
}) {
  const [text, setText] = useState(initialText);
  const [mode, setMode] = useState<NonNullable<RequestPolicy["mode"]>>("balanced");
  const [result, setResult] = useState<CompareResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const completePair = Boolean(result?.adaptive?.answer && result?.baseline?.answer && result.reason !== "baseline_incomplete");
  const directRealtime = (result?.mode ?? mode) === "realtime";
  const adaptiveLabel = directRealtime ? "Realtime direct" : "NeuroRoute";
  async function run() {
    if (!text.trim() || pending) return;
    setPending(true);
    setError(null);
    setResult(null);
    try {
      setResult(await compareText(keyValue, text.trim(), { mode }));
    } catch (cause) {
      setError(message(cause));
    } finally {
      setPending(false);
    }
  }
  return (
    <section
      className="trace-panel trace-live-compare"
      aria-labelledby="live-compare-title"
    >
      <div className="trace-section-head">
        <div>
          <span className="trace-kicker">PAIRED EVALUATION</span>
          <h2 id="live-compare-title">{adaptiveLabel} vs Fixed Pipeline</h2>
        </div>
      </div>
      <p>{adaptiveLabel} answers first. Fixed Pipeline then answers the same question for a side-by-side comparison. An independent judge scores quality when available.</p>
      <fieldset className="trace-compare-modes" disabled={pending}>
        <legend>Choose request mode</legend>
        <div className="trace-compare-mode-grid">
          {([
            ["eco", "Eco", "Favor lower cost"],
            ["balanced", "Balanced", "Balance cost and speed"],
            ["accuracy", "Accuracy", "Favor reliability"],
            ["realtime", "Realtime", "Prioritize latency"],
          ] as const).map(([value, label, description]) => (
            <label key={value} className={mode === value ? "is-selected" : ""}>
              <input type="radio" name="paired-mode" value={value} checked={mode === value}
                onChange={() => { setMode(value); setResult(null); }} />
              <strong>{label}</strong><span>{description}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <label htmlFor="trace-compare-prompt">Text request</label>
      <textarea
        id="trace-compare-prompt"
        value={text}
        onChange={(event) => setText(event.target.value)}
        rows={3}
        disabled={pending}
        placeholder="Enter the exact question to compare"
      />
      <Button
        type="button"
        disabled={!text.trim() || pending}
        onClick={() => void run()}
      >
        {pending ? (
          <LoaderCircle className="trace-spin" size={16} />
        ) : (
          <Play size={16} />
        )}{" "}
        Run comparison
      </Button>
      {error && (
        <p className="trace-error" role="alert">
          {error}
        </p>
      )}
      {result && (
        <div className="trace-live-result" aria-live="polite">
          <p className="trace-compare-mode-result">{(result.mode ?? mode).toUpperCase()} MODE</p>
          <p className="trace-comparison-context">
            <strong>{completePair ? "Both models answered." : "Comparison incomplete."}</strong>{" "}
            {result.status === "judged" ? "An independent judge scored answer quality." : completePair ? "Answer quality was not independently scored; compare the measured values and answers below." : comparisonIssue(result.reason)}
          </p>
          <div className="trace-live-actions">
            {(result.trace_id ?? result.adaptive?.trace_id) && <button type="button" className="trace-inline-link" onClick={() => onTrace((result.trace_id ?? result.adaptive?.trace_id)!)}>Open {adaptiveLabel} trace <ArrowRight size={14} /></button>}
            {completePair && result.adaptive && result.baseline && <ComparisonViewer left={{ label: adaptiveLabel, provider: result.adaptive.provider, model: result.adaptive.model_id, latency: result.adaptive.latency_ms, tokensIn: result.adaptive.tokens_in, tokensOut: result.adaptive.tokens_out, cost: result.adaptive.cost_usd_eq, answer: result.adaptive.answer }} right={{ label: "Fixed Pipeline", provider: "Fixed Pipeline", model: "Configured direct call", latency: result.baseline.latency_ms, tokensIn: result.baseline.tokens_in, tokensOut: result.baseline.tokens_out, cost: result.baseline.cost_usd_eq, answer: result.baseline.answer }} />}
          </div>
          {completePair && result.adaptive && result.baseline && <p className="trace-comparison-context">
            {result.adaptive.cost_usd_eq != null && result.baseline.cost_usd_eq != null && result.baseline.cost_usd_eq < result.adaptive.cost_usd_eq && result.adaptive.latency_ms != null && result.baseline.latency_ms != null && result.baseline.latency_ms < result.adaptive.latency_ms
              ? `This run favored Fixed Pipeline on both latency and reference cost.`
              : "Compare the recorded values below; outcomes vary by request and provider conditions."}
            {" "}{directRealtime ? "Both sides are direct model calls." : "NeuroRoute figures include planning, retrieval and verification calls when used. The baseline figures cover its direct model call."}{result.status === "judged" ? " Quality comes from the independent judge." : " Quality was not scored for this pair."}
          </p>}
          {result.adaptive && (
            <>
              <div className="trace-side-by-side">
                {(
                  [
                    [adaptiveLabel, result.adaptive],
                    ["Fixed Pipeline", result.baseline],
                  ] as const
                ).map(([label, item]) => (
                  <article className="trace-compare-card" key={label}>
                    <span className="trace-kicker">{label.toUpperCase()}</span>
                    <h3>{label === "Fixed Pipeline" ? "Fixed Pipeline" : item?.provider ?? "Unavailable"}</h3>
                    <p>{label === "Fixed Pipeline" ? (item?.answer ? "Configured direct call" : "No answer was returned for this attempt.") : item?.model_id ?? "No model was recorded."}</p>
                    {label === "Fixed Pipeline" && result.reason === "baseline_incomplete" && <p className="trace-muted">Partial answer: the model reached its response limit.</p>}
                    {item && <>
                    <div className="trace-compare-metrics">
                      <span>
                        Quality{" "}
                        <strong>
                          {item.quality == null ? "Not scored" : metric(item.quality * 100, "%", 1)}
                        </strong>
                      </span>
                      <span>
                        Latency{" "}
                        <strong>{metric(item?.latency_ms, " ms")}</strong>
                      </span>
                      <span>Tokens in / out <strong>{item?.tokens_in ?? "Unknown"} / {item?.tokens_out ?? "Unknown"}</strong></span>
                      <span>
                        Reference cost{" "}
                        <strong>{metric(item?.cost_usd_eq, " USD", 6)}</strong>
                      </span>
                    </div>
                    {item.answer && (
                      <div className="trace-compare-answer"><FormattedAnswer text={item.answer} /></div>
                    )}
                    </>}
                  </article>
                ))}
              </div>
              {result.verdict && (
                <p className="trace-verdict">
                  Judge verdict:{" "}
                  <strong>{result.verdict.winner ?? "Unknown"}</strong>
                  {result.verdict.rationale
                    ? ` · ${result.verdict.rationale}`
                    : ""}
                </p>
              )}
            </>
          )}
        </div>
      )}
    </section>
  );
}

export function TracesPage() {
  const { key } = useSession();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const selectedId = params.get("trace") ?? "";
  const [offset, setOffset] = useState(0);
  const [status, setStatus] = useState("");
  const [version, setVersion] = useState<number | null>(null);
  const [compareId, setCompareId] = useState("");
  const [after, setAfter] = useState(0);
  const [events, setEvents] = useState<TraceEvent[]>([]);
  const [eventMore, setEventMore] = useState(false);
  const [replayPending, setReplayPending] = useState(false);
  const [replayError, setReplayError] = useState<string | null>(null);
  const [replayResult, setReplayResult] = useState<string | null>(null);
  const [replayMode, setReplayMode] = useState<"" | "eco" | "balanced" | "accuracy" | "realtime">("");
  const [policyEditing, setPolicyEditing] = useState(false);
  const [policyDraft, setPolicyDraft] = useState<RequestPolicy>({});
  const [activeTab, setActiveTab] = useState<"history" | "details" | "route" | "log" | "actions">(selectedId ? "details" : params.get("compareText") ? "actions" : "history");
  const [actionTab, setActionTab] = useState<"replay" | "comparison" | "paired">(params.get("compareText") ? "paired" : "replay");
  const [actionsOpen, setActionsOpen] = useState(false);

  useEffect(() => {
    if (!actionsOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setActionsOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [actionsOpen]);

  const list = useQuery({
    queryKey: ["traces", key, offset, status],
    queryFn: ({ signal }) => listTraces(key!, offset, status, signal),
    enabled: Boolean(key),
  });
  const comparisonList = useQuery({
    queryKey: ["traces-for-comparison", key],
    queryFn: ({ signal }) => listTraces(key!, 0, "", signal, 100),
    enabled: Boolean(key && selectedId),
  });
  const detail = useQuery({
    queryKey: ["trace", key, selectedId],
    queryFn: ({ signal }) => getTrace(key!, selectedId, signal),
    enabled: Boolean(key && selectedId),
  });
  const other = useQuery({
    queryKey: ["trace", key, compareId],
    queryFn: ({ signal }) => getTrace(key!, compareId, signal),
    enabled: Boolean(key && compareId && compareId !== selectedId),
  });
  const eventPage = useQuery({
    queryKey: ["trace-events", key, selectedId, after],
    queryFn: ({ signal }) => listTraceEvents(key!, selectedId, after, signal),
    enabled: Boolean(key && selectedId),
  });

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setVersion(null);
      setCompareId("");
      setAfter(0);
      setEvents([]);
      setEventMore(false);
      setReplayError(null);
      setReplayResult(null);
      setPolicyEditing(false);
      setPolicyDraft({});
      setReplayMode("");
    }, 0);
    return () => window.clearTimeout(timer);
  }, [selectedId]);

  useEffect(() => {
    if (!eventPage.data) return;
    const page = eventPage.data;
    const timer = window.setTimeout(() => {
      setEvents((current) =>
        after === 0
          ? page.items
          : [
              ...current,
              ...page.items.filter(
                (item) =>
                  !current.some((old) => old.sequence === item.sequence),
              ),
            ],
      );
      setEventMore(page.items.length === 100);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [eventPage.data, after]);

  function select(id: string) {
    setParams(id ? { trace: id } : {});
    setActiveTab(id ? "details" : "history");
    setVersion(null);
    setCompareId("");
    setAfter(0);
    setEvents([]);
    setEventMore(false);
    setReplayError(null);
    setReplayResult(null);
    setPolicyEditing(false);
  }
  async function replay() {
    if (!key || !selectedId || replayPending) return;
    setReplayPending(true);
    setReplayError(null);
    setReplayResult(null);
    try {
      const policy: RequestPolicy | undefined = policyEditing ? policyDraft : replayMode ? { mode: replayMode } : undefined;
      const result = await replayTrace(key, selectedId, policy);
      setReplayResult(result.trace_id);
      await queryClient.invalidateQueries({ queryKey: ["traces", key] });
      await queryClient.invalidateQueries({ queryKey: ["traces-for-comparison", key] });
    } catch (cause) {
      setReplayError(message(cause));
    } finally {
      setReplayPending(false);
    }
  }

  if (!key)
    return (
      <div className="trace-gate">
        <span className="trace-kicker">EXECUTION EXPLORER</span>
        <h1>Connect to inspect real traces.</h1>
        <p>
          Use a user-scoped API key to view your tenant’s inference history and
          event logs.
        </p>
        <Button asChild>
          <Link to="/app/connect">
            Connect API key <ArrowRight size={16} />
          </Link>
        </Button>
      </div>
    );

  const trace = detail.data;
  const plans = trace?.plan_versions ?? [];
  const plan = plans.find((item) => item.version === version) ?? plans.at(-1);
  const selectable = (comparisonList.data?.items ?? []).filter(
    (item) => item.trace_id !== selectedId,
  );

  function chooseAction(action: typeof actionTab) {
    setActionTab(action);
    setActiveTab("actions");
    setActionsOpen(false);
  }

  return (
    <div className="trace-page">
      <header className="trace-heading">
        <div>
          <span className="trace-kicker">EXECUTION EXPLORER</span>
          <h1>See every decision.</h1>
          <p>
            Inspect recorded routes, node attempts, ordered events, and outcomes
            from your own requests.
          </p>
        </div>
        <Button
          type="button"
          variant="secondary"
          onClick={() =>
            void queryClient.invalidateQueries({ queryKey: ["traces", key] })
          }
        >
          <RefreshCw size={16} /> Refresh
        </Button>
      </header>
      <nav className="trace-top-nav" aria-label="Execution trace sections">
        {([
          ["history", "History"],
          ["details", "Trace details"],
          ["route", "Versioned route"],
          ["log", "Ordered log"],
        ] as const).map(([tab, label]) => (
          <button key={tab} type="button" className={activeTab === tab ? "is-active" : ""} aria-current={activeTab === tab ? "page" : undefined} onClick={() => { setActiveTab(tab); setActionsOpen(false); }}>{label}</button>
        ))}
        <div className="trace-actions-menu">
          <button type="button" className={activeTab === "actions" ? "is-active" : ""} aria-expanded={actionsOpen} onClick={() => setActionsOpen((open) => !open)}>Actions {activeTab === "actions" ? `· ${actionTab === "replay" ? "Run again" : actionTab === "comparison" ? "Trace comparison" : "Paired evaluation"}` : ""} ▾</button>
          {actionsOpen && <div className="trace-actions-options">
            <button type="button" onClick={() => chooseAction("replay")}>Run again</button>
            <button type="button" onClick={() => chooseAction("comparison")}>Trace comparison</button>
            <button type="button" onClick={() => chooseAction("paired")}>Paired evaluation</button>
          </div>}
        </div>
      </nav>
      <div className="trace-layout">
        <section
          className="trace-panel trace-list"
          aria-labelledby="trace-list-title"
          hidden={activeTab !== "history"}
        >
          <div className="trace-section-head">
            <div>
              <span className="trace-kicker">HISTORY</span>
              <h2 id="trace-list-title">Requests</h2>
            </div>
            <History size={18} />
          </div>
          <label htmlFor="trace-status">Status</label>
          <select
            id="trace-status"
            value={status}
            onChange={(event) => {
              setStatus(event.target.value);
              setOffset(0);
            }}
          >
            <option value="">All statuses</option>
            {["running", "ok", "cached", "degraded", "failed"].map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
          {list.isPending && <p className="trace-muted">Loading traces…</p>}
          {list.isError && (
            <p className="trace-error" role="alert">
              {message(list.error)}
            </p>
          )}
          {list.data?.items.length === 0 && (
            <p className="trace-muted">
              No traces match this filter. Run a request in the{" "}
              <Link to="/app/playground">Playground</Link> to create one.
            </p>
          )}
          <div className="trace-list-items">
            {list.data?.items.map((item) => (
              <button
                key={item.trace_id}
                type="button"
                className={selectedId === item.trace_id ? "is-active" : ""}
                onClick={() => select(item.trace_id)}
              >
                <span>
                  <strong>
                    {item.origin?.type === "replay"
                      ? "Replay"
                      : item.origin?.type === "compare"
                        ? "Comparison"
                        : "Inference"}
                  </strong>
                  <small className={`trace-status is-${item.status}`}>
                    {item.status}
                  </small>
                </span>
                <span className="trace-list-date">{date(item.created_at)}</span>
                <span className="trace-list-preview">{listIdentity(item)}</span>
              </button>
            ))}
          </div>
          <div className="trace-pagination">
            <Button
              size="sm"
              variant="secondary"
              disabled={offset === 0 || list.isFetching}
              onClick={() => setOffset(Math.max(0, offset - 4))}
            >
              Previous
            </Button>
            <span>
              {list.data?.items.length ? `Showing ${offset + 1}–${offset + list.data.items.length} requests${list.data.next_offset == null ? " · last page" : ""}` : "No requests on this page"}
            </span>
            <Button
              size="sm"
              variant="secondary"
              disabled={list.data?.next_offset == null || list.isFetching}
              onClick={() => setOffset(list.data!.next_offset!)}
            >
              Next
            </Button>
          </div>
        </section>
        <div className="trace-detail-column" hidden={activeTab === "history" || (activeTab === "actions" && actionTab === "paired")}>
          {!selectedId && (
            <div className="trace-panel trace-empty">
              <GitBranch size={35} />
              <h2>Select an execution</h2>
              <p>
                Choose a request to reveal its plan versions, recorded node
                attempts, events, and result.
              </p>
            </div>
          )}
          {selectedId && detail.isPending && (
            <div className="trace-panel trace-empty">
              <LoaderCircle className="trace-spin" size={27} />
              <p>Loading execution…</p>
            </div>
          )}
          {selectedId && detail.isError && (
            <div className="trace-panel">
              <p className="trace-error" role="alert">
                {message(detail.error)}
              </p>
            </div>
          )}
          {trace && (
            <>
              <section className="trace-panel trace-summary" hidden={activeTab !== "details"}>
                <div className="trace-section-head">
                  <div>
                    <span className="trace-kicker">TRACE DETAIL</span>
                    <h2>{identity(trace)}</h2>
                  </div>
                  <span className={`trace-status is-${trace.status}`}>
                    {trace.status}
                  </span>
                </div>
                <p className="trace-meta">
                  {date(trace.created_at)}
                </p>
                <Button variant="secondary" size="sm" type="button" onClick={() => downloadText(`neuroroute-trace-${trace.trace_id}.json`, JSON.stringify(trace, null, 2), "application/json")}><Download size={15} /> Export JSON</Button>
                <div className="trace-summary-metrics">
                  <span>
                    Latency{" "}
                    <strong>{metric(trace.totals?.latency_ms, " ms")}</strong>
                  </span>
                  <span>
                    Tokens in / out{" "}
                    <strong>
                      {trace.totals?.tokens_in ?? "Unknown"} /{" "}
                      {trace.totals?.tokens_out ?? "Unknown"}
                    </strong>
                  </span>
                  <span>
                    Reference cost{" "}
                    <strong>
                      {metric(trace.totals?.cost_usd_eq, " USD", 6)}
                    </strong>
                  </span>
                  {trace.confidence?.reason !== "not_independently_checked" && <span>
                    {trace.confidence?.score == null ? "Independent check" : trace.confidence.calibrated ? "Confidence" : "Confidence index"}{" "}
                    <strong>
                      {trace.confidence?.score == null ? "Unavailable" : metric(trace.confidence.score * 100, "%", 1)}
                    </strong>
                  </span>}
                </div>
                {trace.output?.text && (
                  <div className="trace-answer">
                    <span className="trace-kicker">FINAL ANSWER</span>
                    <FormattedAnswer text={trace.output.text} citations={trace.output.citations} />
                  </div>
                )}
                {trace.output?.abstained && (
                  <p className="trace-muted">
                    Abstained: {trace.output.reason ?? "Reason unavailable"}
                  </p>
                )}
              </section>
              <section className="trace-panel" aria-labelledby="graph-title" hidden={activeTab !== "route"}>
                <div className="trace-section-head">
                  <div>
                    <span className="trace-kicker">VERSIONED ROUTE</span>
                    <h2 id="graph-title">Execution graph</h2>
                  </div>
                  {plans.length > 1 && (
                    <select
                      aria-label="Plan version"
                      value={plan?.version ?? ""}
                      onChange={(event) =>
                        setVersion(Number(event.target.value))
                      }
                    >
                      {plans.map((item) => (
                        <option key={item.version} value={item.version}>
                          Version {item.version}
                        </option>
                      ))}
                    </select>
                  )}
                </div>
                {plan ? (
                  <>
                    <p className="trace-muted">
                      {plan.reason?.replaceAll("_", " ") || "Recorded route"}
                    </p>
                    <GraphViewer
                      key={`${trace.trace_id}-${plan.version}`}
                      plan={plan}
                      attempts={trace.nodes ?? []}
                      label="View full execution graph"
                      backLabel="Back to traces"
                    />
                  </>
                ) : (
                  <p className="trace-muted">
                    No plan was recorded for this request.
                  </p>
                )}
              </section>
              <section className="trace-panel" aria-labelledby="events-title" hidden={activeTab !== "log"}>
                <div className="trace-section-head">
                  <div>
                    <span className="trace-kicker">ORDERED LOG</span>
                    <h2 id="events-title">Events</h2>
                  </div>
                  <span>{events.length} loaded</span>
                </div>
                {eventPage.isError && (
                  <p className="trace-error" role="alert">
                    {message(eventPage.error)}
                  </p>
                )}
                {!eventPage.isPending && events.length === 0 && (
                  <p className="trace-muted">No events recorded.</p>
                )}
                <ol className="trace-events">
                  {events.map((event) => (
                    <li key={event.sequence}>
                      <span className="trace-event-sequence">
                        {event.sequence}
                      </span>
                      <details className="trace-event-detail">
                        <summary><strong>{event.type.replaceAll("_", " ")}</strong><time dateTime={event.ts}>{date(event.ts)}</time></summary>
                        <div className="trace-event-facts">
                          {eventFacts(event).length ? eventFacts(event).map(([label, value]) => <div key={label}><span>{label}</span><strong>{value}</strong></div>) : <p>No additional details were recorded for this event.</p>}
                        </div>
                      </details>
                    </li>
                  ))}
                </ol>
                {eventMore && (
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={eventPage.isFetching}
                    onClick={() => setAfter(events.at(-1)?.sequence ?? 0)}
                  >
                    Load more events
                  </Button>
                )}
              </section>
              <section className="trace-panel" aria-labelledby="replay-title" hidden={activeTab !== "actions" || actionTab !== "replay"}>
                <div className="trace-section-head">
                  <div>
                    <span className="trace-kicker">RUN AGAIN</span>
                    <h2 id="replay-title">Replay request</h2>
                  </div>
                </div>
                <p>Run this text request again with the same or updated settings.</p>
                <div className="trace-mode-guide" aria-label="Routing mode guide"><span><strong>Original</strong> Saved settings</span><span><strong>Eco</strong> Lower cost</span><span><strong>Balanced</strong> Cost and quality</span><span><strong>Accuracy</strong> Higher quality</span><span><strong>Realtime</strong> Prioritize latency</span></div>
                <div className="trace-replay-controls"><label htmlFor="trace-replay-mode">Replay routing mode<select id="trace-replay-mode" value={replayMode} onChange={(event) => { setReplayMode(event.target.value as typeof replayMode); setPolicyEditing(false); }} disabled={replayPending || policyEditing}>
                  <option value="">Original policy</option>
                  <option value="eco">Eco</option><option value="balanced">Balanced</option><option value="accuracy">Accuracy</option><option value="realtime">Realtime</option>
                </select></label>
                <Button type="button" variant="secondary" disabled={replayPending} onClick={() => { if (policyEditing) { setPolicyEditing(false); setReplayMode(""); } else { setPolicyDraft(trace.policy as RequestPolicy ?? {}); setPolicyEditing(true); setReplayMode(""); } }}>{policyEditing ? "Use original settings" : "Customize saved settings"}</Button></div>
                {policyEditing && <ReplayPolicyEditor value={policyDraft} onChange={setPolicyDraft} disabled={replayPending} />}
                <div className="trace-replay-result"><Button className="trace-replay-submit"
                  type="button"
                  disabled={
                    replayPending ||
                    Boolean(trace.input?.has_image || trace.input?.has_audio) ||
                    trace.status === "running"
                  }
                  onClick={() => void replay()}
                >
                  {replayPending ? (
                    <LoaderCircle className="trace-spin" size={16} />
                  ) : (
                    <Play size={16} />
                  )}{" "}
                  Replay text request
                </Button>
                {Boolean(trace.input?.has_image || trace.input?.has_audio) && <p className="trace-muted">This request included media, which is unavailable for replay.</p>}
                {replayError && (
                  <p className="trace-error" role="alert">
                    {replayError}
                  </p>
                )}
                {replayResult && (
                  <button
                    className="trace-inline-link"
                    type="button"
                    onClick={() => select(replayResult)}
                  >
                    Open replay trace <ArrowRight size={14} />
                  </button>
                )}</div>
              </section>
              <section
                className="trace-panel trace-recorded-compare"
                aria-labelledby="trace-compare-title"
                hidden={activeTab !== "actions" || actionTab !== "comparison"}
              >
                <div className="trace-section-head">
                  <div>
                    <span className="trace-kicker">TRACE COMPARISON</span>
                    <h2 id="trace-compare-title">Compare recorded runs</h2>
                  </div>
                </div>
                <p>
                  Select another trace to inspect actual outcomes side by side.
                </p>
                <select
                  aria-label="Comparison trace"
                  value={compareId}
                  onChange={(event) => setCompareId(event.target.value)}
                >
                  <option value="">Choose another recorded request</option>
                  {selectable.map((item) => (
                    <option key={item.trace_id} value={item.trace_id}>
                      {listIdentity(item)} · {date(item.created_at)}
                    </option>
                  ))}
                </select>
                {other.isPending && compareId && (
                  <p className="trace-muted">Loading comparison…</p>
                )}
                {other.isError && (
                  <p className="trace-error" role="alert">
                    {message(other.error)}
                  </p>
                )}
                {other.data && <>
                  {identity(trace) === identity(other.data) ? <ComparisonViewer left={recordedSide(trace, "First run")} right={recordedSide(other.data, "Second run")} /> : <p className="trace-muted">These runs have different visible prompts. Choose two runs of the same question for a routing graph.</p>}
                  <SideBySide left={trace} right={other.data} />
                </>}
              </section>
            </>
          )}
        </div>
      </div>
      <div hidden={activeTab !== "actions" || actionTab !== "paired"}>
        <LiveCompare keyValue={key} onTrace={select} initialText={params.get("compareText") ?? ""} />
      </div>
    </div>
  );
}

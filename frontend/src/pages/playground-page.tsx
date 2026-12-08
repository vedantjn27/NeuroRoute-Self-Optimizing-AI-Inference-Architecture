import {
  ArrowRight,
  AudioLines,
  ChevronDown,
  FileAudio2,
  FileImage,
  Image as ImageIcon,
  LoaderCircle,
  Mic,
  Network,
  Play,
  RotateCcw,
  Square,
  ThumbsDown,
  ThumbsUp,
  Waves,
} from "lucide-react";
import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type KeyboardEvent,
} from "react";
import { Link, useSearchParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiClientError } from "@/lib/api";
import {
  listTextModels,
  previewInference,
  runInference,
  streamInference,
  submitFeedback,
  type InferenceInput,
  type InferenceResult,
  type InputKind,
  type Mode,
  type ModelOption,
  type PlanPreview,
  type ProgressEvent,
  type ToolRequest,
} from "@/lib/inference";
import { useSession } from "@/lib/session";
import { getKnowledgeJob, listDocuments, uploadDocument } from "@/lib/knowledge";
import { getProviderHealth } from "@/lib/providers";
import { GraphViewer } from "@/components/graph-viewer";
import { FormattedAnswer } from "@/components/formatted-answer";
import { ResultDetails } from "@/components/result-details";
import { getTrace, type PlanVersion, type TraceNode, type TraceRecord } from "@/lib/traces";

import "@/playground.css";
import "@/traces.css";

type Working = "preview" | "run" | null;
type ToolKind = "" | "calculator" | "symbolic";
const inputKinds: Array<{
  kind: InputKind;
  label: string;
  icon: typeof Waves;
}> = [
  { kind: "text", label: "Text", icon: Waves },
  { kind: "image", label: "Image", icon: ImageIcon },
  { kind: "audio", label: "Audio", icon: AudioLines },
];
const modes: Array<{ value: Mode; label: string; description: string }> = [
  { value: "eco", label: "Eco", description: "Prioritize efficiency" },
  { value: "balanced", label: "Balanced", description: "Balance constraints" },
  { value: "accuracy", label: "Accuracy", description: "Prioritize quality" },
  { value: "realtime", label: "Realtime", description: "Prioritize latency" },
];

function friendlyError(error: unknown) {
  if (error instanceof ApiClientError) return error.message;
  return "The request could not be completed.";
}

function formatNumber(value: number | null | undefined) {
  return value == null ? "Unknown" : new Intl.NumberFormat().format(value);
}

function formatLatency(value: number | null) {
  if (value == null) return "Unknown";
  return value >= 1000
    ? `${(value / 1000).toFixed(2)} s`
    : `${Math.round(value)} ms`;
}

function formatCost(value: number | null) {
  if (value == null) return "Unknown";
  if (value === 0) return "$0";
  return `$${value.toLocaleString(undefined, { maximumFractionDigits: 6, minimumSignificantDigits: 2 })}`;
}

function safeSource(url: string | undefined) {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" ? parsed.href : null;
  } catch {
    return null;
  }
}

function observedOnly(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(observedOnly).filter((item) => item != null);
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value).flatMap(([key, item]) => {
        const observed = observedOnly(item);
        if (observed == null) return [];
        if (Array.isArray(observed) && observed.length === 0) return [];
        if (typeof observed === "object" && !Array.isArray(observed) && Object.keys(observed).length === 0) return [];
        return [[key, observed]];
      }),
    );
  }
  return value;
}

function ConfidenceSignals({ signals }: { signals: Record<string, number | null> }) {
  const observed = Object.entries(signals).filter(([, value]) => value != null);
  const unavailable = Object.keys(signals).length - observed.length;
  return (
    <div className="play-signal-summary">
      {observed.length ? (
        <dl>
          {observed.map(([name, value]) => (
            <div key={name}><dt>{name.replaceAll("_", " ")}</dt><dd>{Math.round(value! * 100)}%</dd></div>
          ))}
        </dl>
      ) : <p>No confidence signals were measured for this request.</p>}
      {unavailable > 0 && <p className="play-note">{unavailable} {unavailable === 1 ? "signal has" : "signals have"} no measurement for this run. Verifier agreement and grounding appear when their checks apply.</p>}
    </div>
  );
}

function EscalationTimeline({ events }: { events: Array<Record<string, unknown>> }) {
  if (!events.length) return <p>No escalation was needed for this request.</p>;
  return (
    <ol className="play-escalation-list">
      {events.map((event, index) => (
        <li key={index}>
          <strong>{typeof event.chosen_action === "string" ? event.chosen_action.replaceAll("_", " ") : "Escalation"}</strong>
          {typeof event.reason === "string" && <p>{event.reason.replaceAll("_", " ")}</p>}
          {event.from_conf != null && <small>Starting confidence: {String(event.from_conf)}</small>}
          {event.expected_gain != null && <small>Expected gain: {String(event.expected_gain)}</small>}
          {event.expected_cost != null && <small>Expected cost: {String(event.expected_cost)}</small>}
          {event.realized_gain != null && <small>Realized gain: {String(event.realized_gain)}</small>}
        </li>
      ))}
    </ol>
  );
}

function RoutingEvidence({ trace, plan }: { trace: TraceRecord; plan?: PlanVersion }) {
  const attempts = trace.nodes?.filter((node) => node.type === "generate" || node.type === "fuse") ?? [];
  const chosen = [...attempts].reverse().find((node) => node.status === "ok" && node.provider);
  const candidates = plan?.nodes.flatMap((node) => node.candidates ?? []) ?? [];
  const uniqueCandidates = [...new Map(candidates.map((item) => [`${item.provider}/${item.model_id}`, item])).values()];
  const decisions = plan?.decisions?.filter((item) => item.kind === "linucb") ?? [];
  const pulls = Array.isArray(trace.bandit?.arms_pulled) ? trace.bandit.arms_pulled : [];
  const qualitySources = [...new Set(pulls.map((item) => item && typeof item === "object" ? (item as Record<string, unknown>).quality_source : null).filter((item): item is string => typeof item === "string"))];
  return <div className="play-routing-evidence">
    <div className="play-routing-summary"><div><span>Model used</span><strong>{chosen?.provider && chosen.model_id ? `${chosen.provider} · ${chosen.model_id}` : "No model call recorded"}</strong></div><div><span>Eligible candidates</span><strong>{uniqueCandidates.length}</strong></div><div><span>Generation attempts</span><strong>{attempts.length}</strong></div></div>
    {uniqueCandidates.length > 0 && <div><h3>Candidate order</h3><ol className="play-routing-candidates">{uniqueCandidates.slice(0, 6).map((candidate, index) => <li key={`${candidate.provider}/${candidate.model_id}`}><span>{index + 1}</span><strong>{candidate.provider} · {candidate.model_id}</strong>{index === 0 && <small>First planned choice</small>}</li>)}</ol></div>}
    {decisions.length > 0 && <p>Learned routing considered {decisions.length} decision{decisions.length === 1 ? "" : "s"} using previous labeled outcomes. {decisions.some((item) => item.exploration_selected === true) ? "This run included exploration of another eligible model." : "The top learned choice was selected."}</p>}
    {qualitySources.length > 0 && <p>Quality evidence: {qualitySources.map((source) => source.replaceAll("_", " ")).join(", ")}.</p>}
    {uniqueCandidates.length === 0 && !chosen && <p>No eligible model was recorded for this route. Check provider availability and request limits.</p>}
  </div>;
}

function PlanView({ preview, input }: { preview: PlanPreview; input: InferenceInput | null }) {
  const candidates = preview.plan.nodes.find((node) => node.candidates?.length)?.candidates ?? [];
  const routing = preview.routing_policy;
  if (preview.features.route_path === "provider_direct") {
    const candidate = candidates[0];
    return (
      <section className="play-output-card" aria-labelledby="plan-title">
        <div className="play-card-heading">
          <div><span className="play-overline">DRY RUN</span><h2 id="plan-title">Direct Realtime call</h2></div>
          <span className="play-state-pill">No provider call</span>
        </div>
        <p className="play-subtle">Realtime sends text to one configured model. Preview does not generate an answer.</p>
        <GraphViewer plan={preview.plan} attempts={[]} label="View direct call" />
        <p className="play-note">{candidate ? `${candidate.provider} · ${candidate.model_id}` : "The configured model is currently unavailable."}</p>
        <p className="play-note">Documents, images, audio, tools, and independent verification are unavailable in this mode.</p>
        {candidate && <div className="play-plan-estimate"><span>Estimated generation tokens <strong>{formatNumber(preview.estimate.estimated_generation_tokens)}</strong></span><span>Estimated reference cost <strong>{formatCost(preview.estimate.generation_cost_usd_eq)}</strong></span></div>}
      </section>
    );
  }
  return (
    <section className="play-output-card" aria-labelledby="plan-title">
      <div className="play-card-heading">
        <div>
          <span className="play-overline">DRY RUN</span>
          <h2 id="plan-title">Planned execution</h2>
        </div>
        <span className="play-state-pill">No provider call</span>
      </div>
      <p className="play-subtle">
        Preview plans the route without calling a model or generating an answer.
        The actual run may change after retrieval, media processing, verification,
        or provider availability checks. Click Run request to execute it.
      </p>
      <GraphViewer plan={preview.plan} attempts={[]} label="View planned graph" />
      {routing && <div className="play-preview-routing"><div className="play-routing-summary"><div><span>Routing mode</span><strong>{routing.mode.charAt(0).toUpperCase() + routing.mode.slice(1)}</strong></div><div><span>Provider scope</span><strong>{routing.allow_providers?.length ? routing.allow_providers.join(", ") : routing.deny_providers.length ? `All except ${routing.deny_providers.join(", ")}` : "All healthy providers"}</strong></div><div><span>Eligible candidates</span><strong>{routing.eligible_candidate_count}</strong></div></div><p className="play-note">The steps can look the same across modes. Routing mode changes the ranking priorities; provider filters change which models are eligible.</p><div className="play-routing-weights"><span>Cost priority: {Math.round(routing.weights.cost * 100)}%</span><span>Speed priority: {Math.round(routing.weights.latency * 100)}%</span><span>Reliability priority: {Math.round(routing.weights.reliability * 100)}%</span></div>{candidates.length ? <ol className="play-routing-candidates">{candidates.slice(0, 5).map((candidate, index) => <li key={`${candidate.provider}/${candidate.model_id}`}><span>{index + 1}</span><strong>{candidate.provider} · {candidate.model_id}</strong><small>{candidate.estimate_source === "measured" ? "Observed latency" : "Estimated latency"}{candidate.latency_ms != null ? `: ${Math.round(candidate.latency_ms)} ms` : ""}</small></li>)}</ol> : <p className="play-note">No model meets the current provider and budget settings.</p>}</div>}
      {input?.docIds?.length ? <p className="play-note">Knowledge search is limited to {input.docIds.length} selected source{input.docIds.length === 1 ? "" : "s"}.</p> : preview.features.retrieval_requested ? <p className="play-note">Knowledge search is planned across all ready sources.</p> : <p className="play-note">No knowledge source was selected for this route.</p>}
      {preview.plan.nodes.length === 1 && (
        <p className="play-note">
          This route has one planned execution step between the request and planned output.
        </p>
      )}
      <div className="play-plan-estimate">
        <span>
          Estimated generation tokens{" "}
          <strong>
            {formatNumber(preview.estimate.estimated_generation_tokens)}
          </strong>
        </span>
        <span>
          Estimated reference cost{" "}
          <strong>{formatCost(preview.estimate.generation_cost_usd_eq)}</strong>
        </span>
      </div>
      <p className="play-note">
        {preview.estimate.cost_label}. Excludes retrieval, media, verification,
        retries, and provider variance.
      </p>
      {preview.runtime_evidence_pending && (
        <p className="play-note">
          Runtime evidence is pending; the preview does not process attached
          media.
        </p>
      )}
      <details className="play-evidence">
        <summary>Planner evidence</summary>
        <p>
          Preview uses the rules estimator only. Source weights show which
          estimators contributed to this preview: rules 1, LLM 0, and KNN 0.
          They are not model routing weights. An actual run can use the
          configured LLM estimator and query memory when eligible.
        </p>
        <ResultDetails value={{ features: preview.features, reason: preview.plan.reason }} />
      </details>
    </section>
  );
}

function ProgressView({
  events,
  draft,
  working,
  streaming,
}: {
  events: ProgressEvent[];
  draft: string;
  working: Working;
  streaming: boolean;
}) {
  if ((!streaming || working !== "run") && events.length === 0 && !draft)
    return null;
  const plans = events.filter((item) => item.event === "plan_created" || item.event === "plan_extended").map((item) => item.data).filter((data): data is ProgressEvent["data"] & PlanVersion => Array.isArray(data.nodes) && typeof data.version === "number");
  const plan = plans.at(-1);
  const attempts: TraceNode[] = [];
  for (const item of events) {
    if (item.event !== "node_started" && item.event !== "node_finished") continue;
    const nodeId = item.data.node_id;
    if (typeof nodeId !== "string") continue;
    const attempt = typeof item.data.attempt === "number" ? item.data.attempt : 1;
    const existing = attempts.find((row) => row.node_id === nodeId && row.attempt === attempt);
    if (existing) {
      existing.status = typeof item.data.status === "string" ? item.data.status : existing.status;
      if (typeof item.data.tokens_in === "number") existing.tokens_in = item.data.tokens_in;
      if (typeof item.data.tokens_out === "number") existing.tokens_out = item.data.tokens_out;
      if (typeof item.data.latency_ms === "number") existing.latency_ms = item.data.latency_ms;
      if (typeof item.data.cost_usd_eq === "number") existing.cost_usd_eq = item.data.cost_usd_eq;
    } else attempts.push({ node_id: nodeId, type: typeof item.data.type === "string" ? item.data.type : "node", attempt, status: item.event === "node_finished" ? String(item.data.status ?? "finished") : "running", provider: typeof item.data.provider === "string" ? item.data.provider : null, model_id: typeof item.data.model_id === "string" ? item.data.model_id : null, tokens_in: typeof item.data.tokens_in === "number" ? item.data.tokens_in : null, tokens_out: typeof item.data.tokens_out === "number" ? item.data.tokens_out : null, latency_ms: typeof item.data.latency_ms === "number" ? item.data.latency_ms : null, cost_usd_eq: typeof item.data.cost_usd_eq === "number" ? item.data.cost_usd_eq : null });
  }
  return (
    <section className="play-output-card" aria-labelledby="progress-title">
      <div className="play-card-heading">
        <div>
          <span className="play-overline">LIVE EXECUTION</span>
          <h2 id="progress-title">Request activity</h2>
        </div>
        {working === "run" && (
          <LoaderCircle className="play-spin" size={19} aria-label="Running" />
        )}
      </div>
      <ol className="play-events" aria-live="polite">
        {events.map((item, index) => (
          <li key={`${item.id ?? index}-${item.event}`}>
            <span className="play-event-marker" />
            <span>
              <strong>{item.event.replaceAll("_", " ")}</strong>
              <small>
                {typeof item.data.node_id === "string"
                  ? item.data.node_id
                  : typeof item.data.provider === "string"
                    ? item.data.provider
                    : "Execution"}
              </small>
            </span>
          </li>
        ))}
      </ol>
      {plan && <div className="play-live-graph"><GraphViewer plan={plan} attempts={attempts} label="View live graph" /></div>}
      {attempts.length > 0 && <div className="play-live-meters"><span>Node attempts <strong>{attempts.length}</strong></span><span>Reported tokens <strong>{attempts.some((item) => item.tokens_in != null || item.tokens_out != null) ? `${attempts.reduce((sum, item) => sum + (item.tokens_in ?? 0), 0)} in / ${attempts.reduce((sum, item) => sum + (item.tokens_out ?? 0), 0)} out` : "Unknown"}</strong></span><span>Reported reference cost <strong>{attempts.some((item) => item.cost_usd_eq != null) ? formatCost(attempts.reduce((sum, item) => sum + (item.cost_usd_eq ?? 0), 0)) : "Unknown"}</strong></span></div>}
      {events.some((item) => item.event === "escalation" || item.event === "confidence_updated") && (
        <details className="play-evidence">
          <summary>Escalation and confidence timeline</summary>
          <div className="play-timeline-events">
            {events.filter((item) => item.event === "escalation" || item.event === "confidence_updated").map((item, index) => (
              <div key={item.id ?? index}>
                {item.event === "escalation" ? (
                  <>
                    <strong>Added verification step</strong>
                    <p>{typeof item.data.reason === "string" ? item.data.reason.replaceAll("_", " ") : "The route requested further verification."}</p>
                  </>
                ) : (
                  <>
                    <strong>Confidence updated</strong>
                    <p>{typeof item.data.score === "number" ? `${Math.round(item.data.score * 100)}%` : "No confidence score available"}{item.data.calibrated === false ? " · uncalibrated index" : ""}</p>
                    {item.data.raw_signals && typeof item.data.raw_signals === "object" && <ConfidenceSignals signals={item.data.raw_signals as Record<string, number | null>} />}
                  </>
                )}
              </div>
            ))}
          </div>
        </details>
      )}
      {draft && (
        <div className="play-stream-draft">
          <span className="play-overline">
            {working === "run" ? "STREAMING ANSWER" : "PARTIAL OUTPUT"}
          </span>
          <FormattedAnswer text={draft} />
        </div>
      )}
    </section>
  );
}

function RouteDetails({ keyValue, traceId }: { keyValue: string; traceId: string }) {
  const [detailTab, setDetailTab] = useState<"analysis" | "routing" | "escalation" | "budget" | null>(null);
  const trace = useQuery({ queryKey: ["trace", keyValue, traceId], queryFn: ({ signal }) => getTrace(keyValue, traceId, signal) });
  const plan = trace.data?.plan_versions?.at(-1);

  return (
    <section className="play-output-card play-recorded-section play-route-card" aria-label="Recorded execution details">
      <div className="play-recorded-heading">
        <div>
          <span className="play-overline">ROUTE DETAILS</span>
          <h2>Recorded execution and decisions</h2>
        </div>
        {plan && <GraphViewer plan={plan} attempts={trace.data?.nodes ?? []} label="View completed graph" />}
      </div>
      {trace.isPending && <p className="play-note">Loading the recorded route…</p>}
      {trace.isError && <p className="play-note">Trace detail is not available yet. Open Execution traces to retry.</p>}
      {trace.data && (
        trace.data.features?.route_path === "provider_direct" ? (
          <p className="play-note">Realtime sent this text directly to the configured model. No routing, retrieval, or verification steps ran.</p>
        ) : (
        <>
          <div className="play-detail-tabs" role="tablist" aria-label="Execution detail sections">
            {([
              ["analysis", "Request analysis"],
              ["routing", "Routing evidence"],
              ["escalation", "Escalation timeline"],
              ["budget", "Recorded budget"],
            ] as const).map(([id, label]) => (
              <button key={id} type="button" role="tab" aria-selected={detailTab === id} className={detailTab === id ? "is-active" : ""} onClick={() => setDetailTab(id)}>{label}</button>
            ))}
          </div>
          {detailTab && <div className="play-detail-panel" role="tabpanel">
            {detailTab === "analysis" && <section className="play-route-detail-section"><h3>Request analysis</h3>{trace.data.features ? <ResultDetails value={observedOnly(trace.data.features)} /> : <p>No request analysis was recorded.</p>}</section>}
            {detailTab === "routing" && <section className="play-route-detail-section"><h3>Routing evidence</h3><RoutingEvidence trace={trace.data} plan={plan} /></section>}
            {detailTab === "escalation" && <section className="play-route-detail-section"><h3>Escalation timeline</h3><EscalationTimeline events={trace.data.escalations ?? []} /></section>}
            {detailTab === "budget" && <section className="play-route-detail-section"><h3>Recorded budget</h3>{trace.data.budget ? <ResultDetails value={observedOnly(trace.data.budget)} /> : <p>No budget detail was recorded for this request.</p>}</section>}
          </div>}
        </>
        )
      )}
    </section>
  );
}

function ResultView({
  result,
  keyValue,
  input,
}: {
  result: InferenceResult;
  keyValue: string;
  input: InferenceInput | null;
}) {
  const [rating, setRating] = useState<"up" | "down" | null>(null);
  const [comment, setComment] = useState("");
  const [feedbackError, setFeedbackError] = useState<string | null>(null);
  const [feedbackPending, setFeedbackPending] = useState(false);

  async function rate(value: "up" | "down") {
    setFeedbackPending(true);
    setFeedbackError(null);
    try {
      await submitFeedback(keyValue, result.trace_id, value, comment);
      setRating(value);
    } catch (error) {
      setFeedbackError(friendlyError(error));
    } finally {
      setFeedbackPending(false);
    }
  }

  const statusText = result.abstained
    ? "Abstained"
    : result.status === "cached"
      ? "From cache"
      : result.status === "degraded"
        ? "Degraded"
        : result.status === "failed"
          ? "Failed"
          : "Completed";
  return (
    <section
      className="play-output-card play-result"
      aria-labelledby="result-title"
    >
      <div className="play-card-heading">
        <div>
          <span className="play-overline">INFERENCE RESULT</span>
          <h2 id="result-title">Response</h2>
        </div>
        <span className={`play-state-pill play-state-${result.status}`}>
          {statusText}
        </span>
      </div>
      {result.answer ? (
        <div className="play-answer"><FormattedAnswer text={result.answer} citations={result.citations} /></div>
      ) : (
        <p className="play-empty-answer">
          {result.abstained
            ? "The route abstained from answering."
            : "No answer was returned."}{" "}
          {result.reason && <span>{result.reason.replaceAll("_", " ")}</span>}
        </p>
      )}
      {result.partial && (
        <p className="play-alert">
          This is a partial answer. Check the stop reason before relying on it.
        </p>
      )}
      {result.low_confidence && (
        <p className="play-alert">
          The independent check did not confirm this answer. The confidence index is uncalibrated, so this warning does not mean the answer is necessarily incorrect.
        </p>
      )}
      <div className="play-result-facts">
        <span>
          Provider <strong>{result.provider ?? "Not selected"}</strong>
        </span>
        <span>
          Model <strong>{result.model_id ?? "Not selected"}</strong>
        </span>
        <span>
          Stop reason <strong>{result.stop_reason.replaceAll("_", " ")}</strong>
        </span>
      </div>
      <div className="play-metric-grid">
        <div>
          <span>Latency</span>
          <strong>{formatLatency(result.totals.latency_ms)}</strong>
        </div>
        <div>
          <span>Input tokens</span>
          <strong>{formatNumber(result.totals.tokens_in)}</strong>
          {result.totals.tokens_in == null && result.totals.reported_usage?.tokens_in && <small>Reported portion: {formatNumber(result.totals.reported_usage.tokens_in.value)} from {result.totals.reported_usage.tokens_in.reported_calls}/{result.totals.reported_usage.tokens_in.total_calls} calls</small>}
        </div>
        <div>
          <span>Output tokens</span>
          <strong>{formatNumber(result.totals.tokens_out)}</strong>
          {result.totals.tokens_out == null && result.totals.reported_usage?.tokens_out && <small>Reported portion: {formatNumber(result.totals.reported_usage.tokens_out.value)} from {result.totals.reported_usage.tokens_out.reported_calls}/{result.totals.reported_usage.tokens_out.total_calls} calls</small>}
        </div>
        <div>
          <span>Equivalent cost</span>
          <strong>{formatCost(result.totals.cost_usd_eq)}</strong>
          {result.totals.cost_usd_eq == null && result.totals.reported_usage?.cost_usd_eq && <small>Known portion: {formatCost(result.totals.reported_usage.cost_usd_eq.value)} from {result.totals.reported_usage.cost_usd_eq.reported_calls}/{result.totals.reported_usage.cost_usd_eq.total_calls} calls</small>}
        </div>
      </div>
      <p className="play-note">
        Cost uses reference pricing and is not billed spend. Unknown means the
        provider did not report usage or a sourced price is unavailable.
      </p>
      {result.confidence.reason !== "not_independently_checked" && <div className="play-confidence">
        <strong>{result.confidence.score == null ? "Independent check" : result.confidence.calibrated ? "Confidence" : "Confidence index"}</strong>
        <span>{result.confidence.score == null ? "Unavailable" : `${(result.confidence.score * 100).toFixed(2)}%`}</span>
        {result.confidence.score != null && <small>{result.confidence.calibrated ? "Calibrated" : "Uncalibrated index"}</small>}
      </div>}
      {!result.confidence.calibrated && result.confidence.score != null && <p className="play-note">This index has not been calibrated against outcomes, so it is not a measured probability that the answer is correct.</p>}
      {result.confidence.score != null && result.confidence.raw_signals && <div className="play-evidence"><strong>Observed confidence signals</strong><ConfidenceSignals signals={result.confidence.raw_signals} /></div>}
      {result.edge_advice && <div className="play-evidence"><strong>Edge advice</strong><p>{result.edge_advice.reason.replaceAll("_", " ")}. Local execution: {result.edge_advice.can_run_local == null ? "unverified" : result.edge_advice.can_run_local ? "available" : "unavailable"}.</p>{result.edge_advice.declared_local_models.length > 0 && <p>Declared local models: {result.edge_advice.declared_local_models.join(", ")}</p>}</div>}
      {input && (input.policy.max_tokens || input.policy.max_latency_ms || input.policy.max_cost_usd_eq != null) && <div className="play-evidence"><strong>Request budget</strong>{input.policy.max_tokens && <p>Output tokens: {formatNumber(result.totals.tokens_out)} / {input.policy.max_tokens}</p>}{input.policy.max_latency_ms && <p>Latency: {formatLatency(result.totals.latency_ms)} / {input.policy.max_latency_ms} ms</p>}{input.policy.max_cost_usd_eq != null && <p>Equivalent cost: {formatCost(result.totals.cost_usd_eq)} / {formatCost(input.policy.max_cost_usd_eq)}</p>}<small>Measured totals appear when available.</small></div>}
      {result.citations.length > 0 && (
        <div className="play-citations">
          <h3>Sources</h3>
          <ul>
            {result.citations.map((citation) => {
              const href = safeSource(citation.source_url);
              return (
                <li key={citation.chunk_id}>
                  <span>{citation.source_name || (href ? new URL(href).hostname : `Source ${result.citations.indexOf(citation) + 1}`)}</span>
                  {href ? (
                    <a href={href} target="_blank" rel="noreferrer">
                      Open source <ArrowRight size={14} />
                    </a>
                  ) : (
                    <small>Indexed knowledge source</small>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
      <div className="play-result-footer">
        <Link
          className="play-trace-button"
          to={`/app/traces?trace=${encodeURIComponent(result.trace_id)}`}
        >
          <Network size={15} /> Inspect execution
        </Link>
        {input?.kind === "text" && <Link className="play-trace-button" to={`/app/traces?compareText=${encodeURIComponent(input.text.trim())}`}>Compare with Fixed Pipeline <ArrowRight size={15} /></Link>}
        <div className="play-feedback">
          <span>Helpful?</span>
          <button
            type="button"
            disabled={feedbackPending}
            aria-label="Helpful answer"
            aria-pressed={rating === "up"}
            onClick={() => void rate("up")}
          >
            <ThumbsUp size={17} />
          </button>
          <button
            type="button"
            disabled={feedbackPending}
            aria-label="Unhelpful answer"
            aria-pressed={rating === "down"}
            onClick={() => void rate("down")}
          >
            <ThumbsDown size={17} />
          </button>
        </div>
      </div>
      {feedbackError && (
        <p className="play-error" role="alert">
          {feedbackError}
        </p>
      )}
      <label className="play-feedback-comment" htmlFor={`feedback-${result.trace_id}`}>Optional feedback comment
        <textarea id={`feedback-${result.trace_id}`} value={comment} maxLength={1000} disabled={feedbackPending} onChange={(event) => setComment(event.target.value)} rows={2} placeholder="What worked or needs improvement?" />
      </label>
    </section>
  );
}

export function PlaygroundPage() {
  const { key } = useSession();
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();
  const [selectedDocs, setSelectedDocs] = useState<string[]>(() =>
    (searchParams.get("docs") ?? "").split(",").filter(Boolean).slice(0, 50),
  );
  const [attachFile, setAttachFile] = useState<File | null>(null);
  const [attachPending, setAttachPending] = useState(false);
  const [attachJobId, setAttachJobId] = useState<string | null>(null);
  const [attachError, setAttachError] = useState<string | null>(null);
  const attachJob = useQuery({ queryKey: ["kb-job", key, attachJobId], queryFn: ({ signal }) => getKnowledgeJob(key!, attachJobId!, signal), enabled: Boolean(key && attachJobId), refetchInterval: (query) => query.state.data && ["done", "failed", "cancelled"].includes(query.state.data.status) ? false : 2500 });
  const docs = useQuery({
    queryKey: ["kb-documents", key, 0],
    queryFn: ({ signal }) => listDocuments(key!, 0, signal),
    enabled: Boolean(key),
  });
  useEffect(() => {
    const completed = attachJob.data;
    if (completed?.status !== "done" || !key) return;
    void queryClient.invalidateQueries({ queryKey: ["kb-documents", key] }).then(() => setSelectedDocs((current) => current.includes(completed.doc_id) ? current : [...current, completed.doc_id].slice(0, 50)));
  }, [attachJob.data, key, queryClient]);
  const providers = useQuery({ queryKey: ["provider-health", key], queryFn: ({ signal }) => getProviderHealth(key!, signal), enabled: Boolean(key) });
  const [kind, setKind] = useState<InputKind>("text");
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [fileUrl, setFileUrl] = useState<string | null>(null);
  const [fileInputVersion, setFileInputVersion] = useState(0);
  const [recording, setRecording] = useState(false);
  const recorder = useRef<MediaRecorder | null>(null);
  const microphone = useRef<MediaStream | null>(null);
  const [mode, setMode] = useState<Mode | "">("");
  const [maxTokens, setMaxTokens] = useState("");
  const [maxLatency, setMaxLatency] = useState("");
  const [maxCost, setMaxCost] = useState("");
  const [minConfidence, setMinConfidence] = useState("");
  const [abstainBelow, setAbstainBelow] = useState("");
  const [allowedProviders, setAllowedProviders] = useState<string[]>([]);
  const [deniedProviders, setDeniedProviders] = useState<string[]>([]);
  const [battery, setBattery] = useState("");
  const [network, setNetwork] = useState<"good" | "poor" | "offline">("good");
  const [thermal, setThermal] = useState<"normal" | "hot">("normal");
  const [localModels, setLocalModels] = useState("");
  const [temperature, setTemperature] = useState("");
  const [requireCitations, setRequireCitations] = useState(false);
  const [redactPii, setRedactPii] = useState(false);
  const [selectedModel, setSelectedModel] = useState("");
  const [toolKind, setToolKind] = useState<ToolKind>("");
  const [expression, setExpression] = useState("");
  const [toolAction, setToolAction] = useState<
    "solve" | "differentiate" | "integrate" | "simplify"
  >("solve");
  const [variable, setVariable] = useState("x");
  const [stream, setStream] = useState(true);
  const [models, setModels] = useState<ModelOption[]>([]);
  const [modelsError, setModelsError] = useState<string | null>(null);
  const [modelsPending, setModelsPending] = useState(false);
  const [working, setWorking] = useState<Working>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<InferenceResult | null>(null);
  const [lastInput, setLastInput] = useState<InferenceInput | null>(null);
  const [preview, setPreview] = useState<PlanPreview | null>(null);
  const [events, setEvents] = useState<ProgressEvent[]>([]);
  const [draft, setDraft] = useState("");
  const controller = useRef<AbortController | null>(null);
  useEffect(
    () => () => {
      if (fileUrl) URL.revokeObjectURL(fileUrl);
    },
    [fileUrl],
  );

  useEffect(() => {
    if (!key) return;
    const abort = new AbortController();
    void Promise.resolve().then(() => {
      if (!abort.signal.aborted) {
        setModelsPending(true);
        setModelsError(null);
        setModels([]);
      }
    });
    void listTextModels(key, abort.signal)
      .then(setModels)
      .catch((cause) => {
        if (!abort.signal.aborted) setModelsError(friendlyError(cause));
      })
      .finally(() => {
        if (!abort.signal.aborted) setModelsPending(false);
      });
    return () => {
      abort.abort();
    };
  }, [key]);
  useEffect(() => () => controller.current?.abort(), [key]);
  useEffect(() => () => {
    if (recorder.current?.state === "recording") recorder.current.stop();
    microphone.current?.getTracks().forEach((track) => track.stop());
  }, []);

  function switchKind(next: InputKind) {
    if (working || recording) return;
    setKind(next);
    setFile(null);
    setFileUrl(null);
    setError(null);
    setResult(null);
    setLastInput(null);
    setPreview(null);
    setEvents([]);
    setDraft("");
  }

  function chooseFile(event: ChangeEvent<HTMLInputElement>) {
    const selected = event.target.files?.[0] ?? null;
    setFile(selected);
    setFileUrl(selected ? URL.createObjectURL(selected) : null);
    setError(null);
  }

  async function attachDocument() {
    if (!key || !attachFile || attachPending) return;
    setAttachPending(true);
    setAttachError(null);
    try {
      const response = await uploadDocument(key, attachFile);
      setAttachJobId(response.job.job_id);
      setAttachFile(null);
      await queryClient.invalidateQueries({ queryKey: ["kb-documents", key] });
    } catch (cause) { setAttachError(friendlyError(cause)); }
    finally { setAttachPending(false); }
  }

  async function startRecording() {
    if (recording || working) return;
    try {
      if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") throw new Error("Microphone recording is unavailable in this browser or connection.");
      const mime = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"].find((type) => MediaRecorder.isTypeSupported(type));
      if (!mime) throw new Error("This browser cannot record an audio format accepted by the backend.");
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      microphone.current = stream;
      const capture = new MediaRecorder(stream, { mimeType: mime });
      const chunks: Blob[] = [];
      capture.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
      capture.onstop = () => {
        stream.getTracks().forEach((track) => track.stop());
        microphone.current = null;
        recorder.current = null;
        setRecording(false);
        if (!chunks.length) { setError("No audio was captured."); return; }
        const type = mime.startsWith("audio/mp4") ? "audio/mp4" : mime.startsWith("audio/ogg") ? "audio/ogg" : "audio/webm";
        const extension = type === "audio/mp4" ? "m4a" : type === "audio/ogg" ? "ogg" : "webm";
        const captured = new File(chunks, `recording-${Date.now()}.${extension}`, { type });
        setFile(captured);
        setFileUrl(URL.createObjectURL(captured));
        setFileInputVersion((value) => value + 1);
      };
      recorder.current = capture;
      capture.start(1000);
      setRecording(true);
      setError(null);
    } catch (cause) {
      microphone.current?.getTracks().forEach((track) => track.stop());
      microphone.current = null;
      setError(cause instanceof Error ? cause.message : "Microphone access failed.");
    }
  }

  function stopRecording() { recorder.current?.stop(); }

  function buildInput(): InferenceInput {
    if (recording) throw new Error("Stop recording before running the request.");
    if (kind === "text" && !text.trim())
      throw new Error("Enter a text request.");
    if (kind !== "text" && !file) throw new Error(`Select an ${kind} file.`);
    const policy: InferenceInput["policy"] = {};
    if (mode) policy.mode = mode;
    if (maxTokens) {
      const value = Number(maxTokens);
      if (!Number.isInteger(value) || value <= 0)
        throw new Error(
          "Maximum output tokens must be a positive whole number.",
        );
      policy.max_tokens = value;
    }
    if (maxLatency) {
      const value = Number(maxLatency);
      if (!Number.isInteger(value) || value <= 0)
        throw new Error("Maximum latency must be a positive whole number.");
      policy.max_latency_ms = value;
    }
    if (maxCost) {
      const value = Number(maxCost);
      if (!Number.isFinite(value) || value < 0) throw new Error("Maximum equivalent cost must be zero or greater.");
      policy.max_cost_usd_eq = value;
    }
    if (minConfidence) {
      const value = Number(minConfidence);
      if (!Number.isFinite(value) || value < 0 || value > 1)
        throw new Error("Minimum confidence must be between 0 and 1.");
      policy.min_confidence = value;
    }
    if (abstainBelow) {
      const value = Number(abstainBelow);
      if (!Number.isFinite(value) || value < 0 || value > 1) throw new Error("Abstention threshold must be between 0 and 1.");
      policy.abstain_below = value;
    }
    const knownProviders = new Set(providers.data?.map((provider) => provider.provider) ?? []);
    if ([...allowedProviders, ...deniedProviders].some((provider) => !knownProviders.has(provider))) throw new Error("Provider choices have changed. Refresh the page and select them again.");
    if (allowedProviders.length) policy.allow_providers = allowedProviders;
    if (deniedProviders.length) policy.deny_providers = deniedProviders;
    if (allowedProviders.some((provider) => deniedProviders.includes(provider))) throw new Error("A provider cannot be both allowed and denied.");
    const local = localModels.split(",").map((item) => item.trim()).filter(Boolean);
    if (local.length > 20) throw new Error("List at most 20 local models.");
    const batteryValue = battery.trim() ? Number(battery) : null;
    if (batteryValue !== null && (!Number.isFinite(batteryValue) || batteryValue < 0 || batteryValue > 100)) throw new Error("Battery percentage must be between 0 and 100.");
    if (batteryValue !== null || network !== "good" || thermal !== "normal" || local.length) policy.device_profile = { battery_pct: batteryValue, network, thermal, local_models: local };
    if (requireCitations) policy.require_citations = true;
    if (redactPii) policy.redact_pii = true;
    const input: InferenceInput = { kind, text, file, policy, stream };
    if (kind === "text") {
      const readyIds = new Set(
        docs.data
          ?.filter((doc) => doc.status === "ready")
          .map((doc) => doc.doc_id) ?? [],
      );
      if (selectedDocs.some((id) => !readyIds.has(id)))
        throw new Error(
          "A selected knowledge document is no longer ready or available on this page.",
        );
      if (selectedDocs.length) input.docIds = selectedDocs;
      if (temperature) {
        const value = Number(temperature);
        if (!Number.isFinite(value) || value < 0 || value > 2)
          throw new Error("Temperature must be between 0 and 2.");
        input.temperature = value;
      }
      const model = models.find((item) => item.id === selectedModel);
      if (selectedModel && !model)
        throw new Error("The selected model is no longer available.");
      if (model)
        input.model = { provider: model.provider, model_id: model.model_id };
      if (toolKind) {
        if (!expression.trim()) throw new Error("Enter a tool expression.");
        const tool: ToolRequest =
          toolKind === "calculator"
            ? { name: "calculator", expression: expression.trim() }
            : {
                name: "symbolic",
                expression: expression.trim(),
                action: toolAction,
                variable: variable.trim(),
              };
        if (tool.name === "symbolic" && !/^[a-zA-Z]$/.test(tool.variable))
          throw new Error("Symbolic variable must be one letter.");
        input.tool = tool;
      }
    }
    return input;
  }

  async function execute(action: "preview" | "run") {
    if (!key || working || controller.current) return;
    let input: InferenceInput;
    try {
      input = buildInput();
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "Check the request fields.",
      );
      return;
    }
    const abort = new AbortController();
    controller.current = abort;
    setWorking(action);
    setError(null);
    setResult(null);
    setLastInput(input);
    setPreview(null);
    setEvents([]);
    setDraft("");
    try {
      if (action === "preview")
        setPreview(await previewInference(key, input, abort.signal));
      else if (input.stream) {
        const final = await streamInference(
          key,
          input,
          (event) => {
            if (event.event === "token" && typeof event.data.text === "string")
              setDraft((current) => current + event.data.text);
            else if (event.event !== "done")
              setEvents((current) => {
                const next = [...current, event];
                if (next.length <= 500) return next;
                const latestPlan = [...next].reverse().find((item) => item.event === "plan_created" || item.event === "plan_extended");
                return latestPlan ? [latestPlan, ...next.slice(-450)] : next.slice(-450);
              });
          },
          abort.signal,
        );
        setResult(final);
      } else setResult(await runInference(key, input, abort.signal));
    } catch (cause) {
      if (cause instanceof DOMException && cause.name === "AbortError")
        setError(
          "The browser request was stopped. Check trace history for any persisted partial run.",
        );
      else setError(friendlyError(cause));
    } finally {
      controller.current = null;
      setWorking(null);
    }
  }

  function cancel() {
    controller.current?.abort();
  }
  function onPromptKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      void execute("run");
    }
  }

  if (!key)
    return (
      <div className="play-connect-gate">
        <span className="play-overline">INFERENCE PLAYGROUND</span>
        <h1>Connect to run a real request.</h1>
        <p>
          Use a user-scoped NeuroRoute API key to access text, image, and audio
          inference.
        </p>
        <Button asChild>
          <Link to="/app/connect">
            Connect API key <ArrowRight size={17} />
          </Link>
        </Button>
      </div>
    );

  return (
    <div className="play-page">
      <header className="play-page-heading">
        <div>
          <span className="play-overline">INFERENCE PLAYGROUND</span>
          <h1>Follow the intelligence.</h1>
          <p>
            Send a request, preview its route, and inspect the result.
          </p>
        </div>
        <div className="play-heading-art" aria-hidden="true">
          <img
            src="/media/neural-crystal-cluster.webp"
            alt=""
            width="770"
            height="772"
          />
        </div>
      </header>
      <div className={`play-workspace ${result ? "has-route" : ""}`}>
        <div className="play-composer-column">
          <section className="play-composer" aria-labelledby="composer-title">
            <div className="play-card-heading">
              <div>
                <span className="play-overline">CREATE A REQUEST</span>
                <h2 id="composer-title">Input</h2>
              </div>
              <span className="play-key-connected">
                <span /> Connected
              </span>
            </div>
            <div
              className="play-kind-tabs"
              role="group"
              aria-label="Input type"
            >
              {inputKinds.map(({ kind: option, label, icon: Icon }) => (
                <button
                  key={option}
                  type="button"
                  className={kind === option ? "is-active" : ""}
                  aria-pressed={kind === option}
                  disabled={Boolean(working || recording)}
                  onClick={() => switchKind(option)}
                >
                  <Icon size={17} /> {label}
                </button>
              ))}
            </div>
            <div className="play-field">
              <label htmlFor="play-prompt">
                {kind === "text"
                  ? "Your request"
                  : kind === "image"
                    ? "Question about this image (optional)"
                    : "Question about this audio (optional)"}
              </label>
              <textarea
                id="play-prompt"
                value={text}
                onChange={(event) => setText(event.target.value)}
                onKeyDown={onPromptKey}
                disabled={Boolean(working)}
                placeholder={
                  kind === "text"
                    ? "Ask your question"
                    : "Add context or leave blank"
                }
                rows={6}
              />
            </div>
            {kind !== "text" && (
              <div className="play-field">
                <label htmlFor="play-file">
                  {kind === "image" ? "Image file" : "Audio file"}
                </label>
                <Input
                  id="play-file"
                  type="file"
                  key={`${kind}-${fileInputVersion}`}
                  accept={
                    kind === "image"
                      ? ".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp"
                      : ".wav,.mp3,.flac,.ogg,.webm,.m4a,.mp4,audio/*"
                  }
                  onChange={chooseFile}
                  disabled={Boolean(working || recording)}
                />
                {kind === "audio" && <Button type="button" variant="secondary" disabled={Boolean(working)} onClick={() => recording ? stopRecording() : void startRecording()}>{recording ? <><Square size={16} /> Stop recording</> : <><Mic size={16} /> Record microphone</>}</Button>}
                {file && (
                  <div className="play-file-preview">
                    {kind === "image" && fileUrl ? (
                      <img src={fileUrl} alt={`Selected file: ${file.name}`} />
                    ) : kind === "audio" && fileUrl ? (
                      <audio
                        controls
                        src={fileUrl}
                        aria-label={`Preview ${file.name}`}
                      />
                    ) : kind === "image" ? (
                      <FileImage size={22} />
                    ) : (
                      <FileAudio2 size={22} />
                    )}
                    <div>
                      <strong>{file.name}</strong>
                      <span>{(file.size / 1024 / 1024).toFixed(2)} MB</span>
                    </div>
                    <button
                      type="button"
                      disabled={Boolean(working)}
                      onClick={() => {
                        setFile(null);
                        setFileUrl(null);
                        setFileInputVersion((value) => value + 1);
                      }}
                      aria-label="Remove selected file"
                    >
                      ×
                    </button>
                  </div>
                )}
                <p className="play-helper">
                  {kind === "image"
                    ? "PNG, JPEG, or WebP. File type and size are checked before processing."
                    : "WAV, MP3, FLAC, Ogg, WebM, or M4A. File type and size are checked before processing."}
                </p>
              </div>
            )}
            {kind === "text" && (
              <div className="play-field">
                <label htmlFor="play-model">Model selection</label>
                <select
                  id="play-model"
                  className="play-select"
                  value={selectedModel}
                  onChange={(event) => setSelectedModel(event.target.value)}
                  disabled={Boolean(working) || modelsPending}
                >
                  <option value="">Automatic routing</option>
                  {models.map((model) => (
                    <option value={model.id} key={model.id}>
                      {model.provider} / {model.model_id}
                    </option>
                  ))}
                </select>
                {modelsPending && (
                  <p className="play-helper">Loading available models…</p>
                )}
                {modelsError && (
                  <p className="play-error" role="alert">
                    Model list: {modelsError}. Check the connection or retry
                    later.
                  </p>
                )}
                {!modelsPending && !modelsError && models.length === 0 && (
                  <p className="play-helper">
                    No manually selectable text models are currently reported.
                  </p>
                )}
              </div>
            )}
            {kind === "text" && (
              <div className="play-field">
                <label>Knowledge sources (optional)</label>
                <p className="play-helper">NeuroRoute searches indexed sources when the request calls for them. Select specific documents to limit retrieval to those sources.</p>
                <div className="play-attach"><Input type="file" accept=".txt,.pdf,.docx" aria-label="Attach a new knowledge document" disabled={attachPending || Boolean(working)} onChange={(event) => setAttachFile(event.target.files?.[0] ?? null)} /><Button type="button" variant="secondary" disabled={!attachFile || attachPending || Boolean(working)} onClick={() => void attachDocument()}>{attachPending ? "Uploading…" : "Upload and attach"}</Button><small>The document is saved to your knowledge base and selected after ingestion finishes.</small>{attachJob.data && <p>Ingestion: {attachJob.data.status} · {attachJob.data.progress} chunks processed</p>}{attachJob.isError && <p className="play-error">{friendlyError(attachJob.error)}</p>}{attachError && <p className="play-error" role="alert">{attachError}</p>}</div>
                {docs.isPending && (
                  <p className="play-helper">Loading documents…</p>
                )}
                {docs.isError && (
                  <p className="play-error" role="alert">
                    Documents: {friendlyError(docs.error)}
                  </p>
                )}
                {docs.data?.filter((doc) => doc.status === "ready").length ===
                  0 && (
                  <p className="play-helper">
                    No ready documents on this page.{" "}
                    <Link to="/app/knowledge">Open Knowledge base</Link> to
                    upload one.
                  </p>
                )}
                <div className="play-doc-options">
                  {docs.data
                    ?.filter((doc) => doc.status === "ready")
                    .map((doc) => (
                      <label key={doc.doc_id}>
                        <input
                          type="checkbox"
                          checked={selectedDocs.includes(doc.doc_id)}
                          disabled={Boolean(working)}
                          onChange={() =>
                            setSelectedDocs((current) =>
                              current.includes(doc.doc_id)
                                ? current.filter((id) => id !== doc.doc_id)
                                : [...current, doc.doc_id].slice(0, 50),
                            )
                          }
                        />
                        <span>{doc.name}</span>
                      </label>
                    ))}
                </div>
              </div>
            )}
            <details className="play-advanced">
              <summary>
                Request controls <ChevronDown size={17} />
              </summary>
              <div className="play-controls">
                <div className="play-field">
                  <label htmlFor="play-mode">Routing mode</label>
                  <select
                    id="play-mode"
                    className="play-select"
                    value={mode}
                    onChange={(event) =>
                      setMode(event.target.value as Mode | "")
                    }
                    disabled={Boolean(working)}
                  >
                    <option value="">Recommended setting</option>
                    {modes.map((item) => (
                      <option key={item.value} value={item.value}>
                        {item.label} — {item.description}
                      </option>
                    ))}
                  </select>
                  {mode === "realtime" && <p className="play-note">Realtime makes one direct text model call. Use another mode for documents, images, audio, tools, or verification.</p>}
                </div>
                <div className="play-control-grid">
                  <div className="play-field">
                    <label htmlFor="play-tokens">Max output tokens</label>
                    <Input
                      id="play-tokens"
                      type="number"
                      min="1"
                      step="1"
                      value={maxTokens}
                      onChange={(event) => setMaxTokens(event.target.value)}
                      disabled={Boolean(working)}
                      placeholder="Recommended setting"
                    />
                  </div>
                  <div className="play-field">
                    <label htmlFor="play-latency">Max latency (ms)</label>
                    <Input
                      id="play-latency"
                      type="number"
                      min="1"
                      step="1"
                      value={maxLatency}
                      onChange={(event) => setMaxLatency(event.target.value)}
                      disabled={Boolean(working)}
                      placeholder="Recommended setting"
                    />
                  </div>
                  <div className="play-field">
                    <label htmlFor="play-confidence">Minimum confidence</label>
                    <Input
                      id="play-confidence"
                      type="number"
                      min="0"
                      max="1"
                      step="0.01"
                      value={minConfidence}
                      onChange={(event) => setMinConfidence(event.target.value)}
                      disabled={Boolean(working)}
                      placeholder="Optional, 0–1"
                    />
                  </div>
                  <div className="play-field"><label htmlFor="play-cost">Maximum equivalent cost (USD)</label><Input id="play-cost" type="number" min="0" step="0.000001" value={maxCost} onChange={(event) => setMaxCost(event.target.value)} disabled={Boolean(working)} placeholder="No request cap" /></div>
                  <div className="play-field"><label htmlFor="play-abstain">Abstain below confidence</label><Input id="play-abstain" type="number" min="0" max="1" step="0.01" value={abstainBelow} onChange={(event) => setAbstainBelow(event.target.value)} disabled={Boolean(working)} placeholder="Backend default" /></div>
                  {kind === "text" && (
                    <div className="play-field">
                      <label htmlFor="play-temperature">Temperature</label>
                      <Input
                        id="play-temperature"
                        type="number"
                        min="0"
                        max="2"
                        step="0.1"
                        value={temperature}
                        onChange={(event) => setTemperature(event.target.value)}
                        disabled={Boolean(working)}
                        placeholder="Provider default"
                      />
                    </div>
                  )}
                </div>
                <div className="play-policy-group"><strong>Provider policy</strong><p className="play-helper">Allow only selected providers, or exclude selected providers. Leave both empty for automatic routing.</p>{providers.isError && <p className="play-error">Provider status: {friendlyError(providers.error)}</p>}<div className="play-provider-options">{providers.data?.map((provider) => <div key={provider.provider}><span>{provider.provider}</span><label><input type="checkbox" checked={allowedProviders.includes(provider.provider)} disabled={Boolean(working)} onChange={(event) => setAllowedProviders((current) => event.target.checked ? [...current, provider.provider] : current.filter((item) => item !== provider.provider))} /> Allow only</label><label><input type="checkbox" checked={deniedProviders.includes(provider.provider)} disabled={Boolean(working)} onChange={(event) => setDeniedProviders((current) => event.target.checked ? [...current, provider.provider] : current.filter((item) => item !== provider.provider))} /> Deny</label></div>)}</div></div>
                <div className="play-policy-group"><strong>Device simulator</strong><p className="play-helper">These values are sent to the backend as a policy profile. Offline mode makes no cloud calls; local execution is not claimed unless implemented.</p><div className="play-control-grid"><div className="play-field"><label htmlFor="play-battery">Battery (%)</label><Input id="play-battery" type="number" min="0" max="100" value={battery} onChange={(event) => setBattery(event.target.value)} disabled={Boolean(working)} placeholder="Unknown" /></div><div className="play-field"><label htmlFor="play-network">Network</label><select id="play-network" className="play-select" value={network} onChange={(event) => setNetwork(event.target.value as typeof network)} disabled={Boolean(working)}><option value="good">Good</option><option value="poor">Poor</option><option value="offline">Offline</option></select></div><div className="play-field"><label htmlFor="play-thermal">Thermal state</label><select id="play-thermal" className="play-select" value={thermal} onChange={(event) => setThermal(event.target.value as typeof thermal)} disabled={Boolean(working)}><option value="normal">Normal</option><option value="hot">Hot</option></select></div><div className="play-field"><label htmlFor="play-local-models">Declared local models</label><Input id="play-local-models" value={localModels} onChange={(event) => setLocalModels(event.target.value)} disabled={Boolean(working)} placeholder="Comma-separated IDs" /></div></div></div>
                <label className="play-toggle">
                  <input
                    type="checkbox"
                    checked={requireCitations}
                    onChange={(event) =>
                      setRequireCitations(event.target.checked)
                    }
                    disabled={Boolean(working)}
                  />
                  <span>
                    <strong>Require citations</strong>
                    <small>
                      May abstain when supported sources are unavailable.
                    </small>
                  </span>
                </label>
                <label className="play-toggle">
                  <input
                    type="checkbox"
                    checked={redactPii}
                    onChange={(event) => setRedactPii(event.target.checked)}
                    disabled={Boolean(working)}
                  />
                  <span>
                    <strong>Redact detected personal data</strong>
                    <small>
                      Backend applies its configured detection rules.
                    </small>
                  </span>
                </label>
                {kind === "text" && (
                  <div className="play-tool-controls">
                    <div className="play-field">
                      <label htmlFor="play-tool">Guarded tool</label>
                      <select
                        id="play-tool"
                        className="play-select"
                        value={toolKind}
                        onChange={(event) =>
                          setToolKind(event.target.value as ToolKind)
                        }
                        disabled={Boolean(working)}
                      >
                        <option value="">None</option>
                        <option value="calculator">Calculator</option>
                        <option value="symbolic">Symbolic math</option>
                      </select>
                    </div>
                    {toolKind && (
                      <div className="play-field">
                        <label htmlFor="play-expression">Expression</label>
                        <Input
                          id="play-expression"
                          value={expression}
                          onChange={(event) =>
                            setExpression(event.target.value)
                          }
                          disabled={Boolean(working)}
                          placeholder="Enter an expression"
                        />
                      </div>
                    )}
                    {toolKind === "symbolic" && (
                      <div className="play-control-grid">
                        <div className="play-field">
                          <label htmlFor="play-action">Action</label>
                          <select
                            id="play-action"
                            className="play-select"
                            value={toolAction}
                            onChange={(event) =>
                              setToolAction(
                                event.target.value as typeof toolAction,
                              )
                            }
                            disabled={Boolean(working)}
                          >
                            <option value="solve">Solve</option>
                            <option value="differentiate">Differentiate</option>
                            <option value="integrate">Integrate</option>
                            <option value="simplify">Simplify</option>
                          </select>
                        </div>
                        <div className="play-field">
                          <label htmlFor="play-variable">Variable</label>
                          <Input
                            id="play-variable"
                            maxLength={1}
                            value={variable}
                            onChange={(event) =>
                              setVariable(event.target.value)
                            }
                            disabled={Boolean(working)}
                          />
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </details>
            <div className="play-composer-footer">
              <label className="play-stream-toggle">
                <input
                  type="checkbox"
                  checked={stream}
                  onChange={(event) => setStream(event.target.checked)}
                  disabled={Boolean(working)}
                />{" "}
                Stream progress
              </label>
              <div className="play-actions">
                <Button
                  type="button"
                  variant="secondary"
                  disabled={Boolean(working || recording)}
                  onClick={() => void execute("preview")}
                >
                  Preview route
                </Button>
                {working ? (
                  <Button type="button" onClick={cancel}>
                    <Square size={15} /> Stop request
                  </Button>
                ) : (
                  <Button type="button" disabled={recording} onClick={() => void execute("run")}>
                    <Play size={16} /> Run request
                  </Button>
                )}
              </div>
            </div>
            <p className="play-shortcut">
              Ctrl/⌘ + Enter to run. Preview does not call a provider.
            </p>
          </section>
          {result && <RouteDetails key={result.trace_id} keyValue={key} traceId={result.trace_id} />}
        </div>
        <div className="play-output-column">
          {error && (
            <div className="play-error-banner" role="alert">
              <span>{error}</span>
              <button
                type="button"
                onClick={() => setError(null)}
                aria-label="Dismiss error"
              >
                ×
              </button>
            </div>
          )}
          {working && !preview && !result && (
            <div className="play-running-note">
              <LoaderCircle className="play-spin" size={17} />{" "}
              {working === "preview"
                ? "Building a dry-run plan…"
                : "Running your request…"}
            </div>
          )}
          {preview && <PlanView preview={preview} input={lastInput} />}
          <ProgressView
            events={events}
            draft={result ? "" : draft}
            working={working}
            streaming={stream}
          />
          {result && (
            <ResultView key={result.trace_id} result={result} keyValue={key} input={lastInput} />
          )}
          {!working && !preview && !result && events.length === 0 && !error && (
            <div className="play-empty-state">
              <div className="play-empty-art">
                <img
                  src="/media/neural-signal-distribution.webp"
                  alt=""
                  width="1408"
                  height="763"
                />
              </div>
              <span className="play-overline">WAITING FOR A REQUEST</span>
              <h2>See the route unfold.</h2>
              <p>
                Choose an input, preview its plan, or run it to see the
                backend’s actual answer and execution details.
              </p>
            </div>
          )}
          {(preview || result || events.length > 0) && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setPreview(null);
                setResult(null);
                setEvents([]);
                setDraft("");
                setError(null);
              }}
              disabled={Boolean(working)}
            >
              <RotateCcw size={15} /> Clear results
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}

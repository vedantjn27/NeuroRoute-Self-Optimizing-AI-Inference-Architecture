import { useQuery } from "@tanstack/react-query";
import { Download, FileBarChart2, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import { apiBaseUrl, apiRequest, errorFromResponse } from "@/lib/api";
import { useSession } from "@/lib/session";
import "@/reports.css";

interface Review {
  generated_at: string; period_days: number; sample_truncated: boolean; methodology: string;
  overview: { requests: number; completed: number; latency_ms: { mean: number | null; p95: number | null }; cache_hit_rate: number | null };
  requests_series: { items: Array<{ bucket: string; value: number }> };
  models: { items: Array<{ provider: string; model_id: string; calls: number }> };
  calibration: { sample_size: number; ece: number | null };
  savings: { paired_samples: number; metrics: Record<string, { mean: number | null; samples: number }> };
  benchmarks: Array<{ run_id: string; status: string; summary: { total: number; judged: number; adaptive_mean_quality: number | null; baseline_mean_quality: number | null } }>;
  knowledge: { items: Array<{ doc_id: string; filename: string | null; status: string }> };
  coverage: Record<string, boolean>;
}

export function ReportsPage() {
  const { key } = useSession();
  const [days, setDays] = useState<7 | 30 | 90>(30);
  const [downloading, setDownloading] = useState<"pdf" | "xlsx" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const report = useQuery({ queryKey: ["review-report", key, days], queryFn: ({ signal }) => apiRequest<Review>(`/v1/reports/review?days=${days}`, { key: key!, signal }), enabled: Boolean(key) });

  async function download(format: "pdf" | "xlsx") {
    if (!key || downloading) return;
    setDownloading(format); setError(null);
    try {
      const response = await fetch(`${apiBaseUrl}/v1/reports/review.${format}?days=${days}`, { headers: { Authorization: `Bearer ${key}` }, cache: "no-store" });
      if (!response.ok) throw await errorFromResponse(response);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a"); anchor.href = url; anchor.download = `neuroroute-review-${days}d.${format}`;
      document.body.append(anchor); anchor.click(); anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Report download failed."); }
    finally { setDownloading(null); }
  }

  const data = report.data;
  return <div className="reports-page">
    <div className="page-intro"><div><span className="eyebrow">MEASURED WORKSPACE REVIEW</span><h1>Review reports</h1><p>Bring your recorded inference, routing, feedback, benchmark, and knowledge results into one readable report.</p></div></div>
    <div className="report-toolbar"><label>Review period <select value={days} onChange={(event) => setDays(Number(event.target.value) as 7 | 30 | 90)}><option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option></select></label><Button variant="secondary" onClick={() => void report.refetch()} disabled={report.isFetching}><RefreshCw size={16} /> Refresh</Button><Button onClick={() => void download("pdf")} disabled={!data || Boolean(downloading)}><Download size={16} /> {downloading === "pdf" ? "Preparing…" : "Download PDF"}</Button><Button onClick={() => void download("xlsx")} disabled={!data || Boolean(downloading)}><Download size={16} /> {downloading === "xlsx" ? "Preparing…" : "Download Excel"}</Button></div>
    {error && <p className="form-error" role="alert">{error}</p>}
    {report.isPending && <p className="report-state">Loading your recorded results…</p>}
    {report.isError && <p className="form-error" role="alert">{report.error instanceof Error ? report.error.message : "Could not load the report."}</p>}
    {data && <>
      <section className="report-summary" aria-label="Review summary"><div><span>Requests</span><strong>{data.overview.requests.toLocaleString()}</strong></div><div><span>Completed</span><strong>{data.overview.completed.toLocaleString()}</strong></div><div><span>Mean latency</span><strong>{data.overview.latency_ms.mean == null ? "Not measured" : `${data.overview.latency_ms.mean.toFixed(1)} ms`}</strong></div><div><span>Judged pairs</span><strong>{data.savings.paired_samples}</strong></div></section>
      <section className="report-panel"><h2><FileBarChart2 size={20} /> Review coverage</h2><p>These indicators show which features have recorded evidence in this period.</p><div className="report-coverage">{Object.entries(data.coverage).map(([name, present]) => <div key={name}><span>{name.replaceAll("_", " ")}</span><strong className={present ? "report-present" : "report-absent"}>{present ? "Recorded" : "No result yet"}</strong></div>)}</div></section>
      <div className="report-grid"><section className="report-panel"><h2>Request activity</h2>{data.requests_series.items.length ? <div className="report-chart" role="img" aria-label="Requests per day"><ResponsiveContainer width="100%" height="100%"><BarChart data={data.requests_series.items}><CartesianGrid stroke="#544067" strokeDasharray="3 5" /><XAxis dataKey="bucket" tick={{ fill: "#d1c0df", fontSize: 10 }} /><YAxis tick={{ fill: "#d1c0df", fontSize: 10 }} /><Tooltip contentStyle={{ background: "#1e1130", color: "#fff", border: "1px solid #8665a7" }} /><Bar dataKey="value" name="Requests" fill="#b987ed" radius={[5,5,0,0]} /></BarChart></ResponsiveContainer></div> : <p>No requests recorded in this period.</p>}</section><section className="report-panel"><h2>Model usage</h2>{data.models.items.length ? <div className="report-model-list">{data.models.items.slice(0, 10).map((item) => <div key={`${item.provider}/${item.model_id}`}><span>{item.provider} / {item.model_id}</span><strong>{item.calls} calls</strong></div>)}</div> : <p>No model calls recorded in this period.</p>}</section></div>
      <div className="report-grid"><section className="report-panel"><h2>Benchmark evaluations</h2>{data.benchmarks.length ? <div className="report-model-list">{data.benchmarks.map((run, index) => <div key={run.run_id}><span>Evaluation {index + 1}<small>{run.status} · {run.summary.judged} of {run.summary.total} judged</small></span><strong>{run.summary.adaptive_mean_quality == null ? "Unjudged" : `${(run.summary.adaptive_mean_quality * 100).toFixed(1)}% adaptive quality`}</strong></div>)}</div> : <p>No benchmark runs recorded.</p>}</section><section className="report-panel"><h2>Knowledge and confidence</h2><div className="report-model-list"><div><span>Knowledge documents shown</span><strong>{data.knowledge.items.length}</strong></div><div><span>Rated confidence samples</span><strong>{data.calibration.sample_size}</strong></div><div><span>Expected calibration error</span><strong>{data.calibration.ece == null ? "Not measured" : `${(data.calibration.ece * 100).toFixed(1)}%`}</strong></div></div></section></div>
      <p className="report-method">{data.methodology}{data.sample_truncated ? " The sample cap was reached, so some values cover only part of the selected period." : ""}</p>
    </>}
  </div>;
}

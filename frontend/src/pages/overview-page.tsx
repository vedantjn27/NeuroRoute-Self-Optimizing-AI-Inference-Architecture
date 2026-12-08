import { useQuery } from "@tanstack/react-query";
import { Activity, ArrowRight, ArrowUpRight, GitBranch, Sparkles } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { Button } from "@/components/ui/button";
import { getAnalyticsOverview, getAnalyticsSeries, getSavingsAnalytics, type AnalyticsMetric } from "@/lib/analytics";
import { useSession } from "@/lib/session";
import "@/overview.css";

const measures: Array<{ value: AnalyticsMetric; label: string }> = [
  { value: "requests", label: "Requests" },
  { value: "latency_ms", label: "Latency" },
  { value: "cost_usd_eq", label: "Reference cost" },
];

function signed(value: number | null, unit: string) {
  if (value == null) return "Awaiting a measured pair";
  return `${value > 0 ? "+" : ""}${unit === " USD" ? value.toFixed(6) : Math.round(value).toLocaleString()}${unit}`;
}

export function OverviewPage() {
  const { key, account } = useSession();
  const [metric, setMetric] = useState<AnalyticsMetric>("requests");
  const overview = useQuery({ queryKey: ["overview-activity", key], queryFn: ({ signal }) => getAnalyticsOverview(key!, 30, signal), enabled: Boolean(key) });
  const savings = useQuery({ queryKey: ["overview-comparisons", key], queryFn: ({ signal }) => getSavingsAnalytics(key!, 30, signal), enabled: Boolean(key) });
  const series = useQuery({ queryKey: ["overview-series", key, metric], queryFn: ({ signal }) => getAnalyticsSeries(key!, 30, metric, "day", signal), enabled: Boolean(key) });
  const activity = overview.data;
  const comparison = savings.data;
  const values = series.data?.items.map((item) => ({ date: new Date(item.bucket).toLocaleDateString(undefined, { month: "short", day: "numeric" }), value: item.value })) ?? [];

  return <div className="page-stack overview-page">
    <div className="page-intro"><div><span className="eyebrow">YOUR NEUROROUTE WORKSPACE</span><h1>Make every route count.</h1><p>Welcome, {account?.name}. Explore real requests, measured outcomes, and the paths behind them.</p></div><Button asChild><Link to="/app/playground">New request <ArrowRight size={17} /></Link></Button></div>
    <section className="overview-stage" aria-labelledby="overview-stage-title"><div className="overview-stage-copy"><span className="eyebrow">LAST 30 DAYS</span><h2 id="overview-stage-title">The path is the product.</h2><p>NeuroRoute adapts the execution path to each request. The numbers below come from your recorded activity.</p><div className="overview-stage-links"><Link to="/app/traces">Explore routes <GitBranch size={16} /></Link><Link to="/app/analytics">Detailed analytics <ArrowUpRight size={16} /></Link></div></div><div className="overview-stage-orbit" aria-hidden="true"><span className="overview-orbit-core"><Sparkles size={28} /></span><span className="overview-orbit-ring overview-orbit-ring-one" /><span className="overview-orbit-ring overview-orbit-ring-two" /><i /><i /><i /></div></section>
    <div className="overview-metrics" aria-label="Recorded activity">
      <section><span>Requests completed</span><strong>{activity ? activity.completed.toLocaleString() : overview.isError ? "Unavailable" : "…"}</strong><small>Across the selected 30 day window</small></section>
      <section><span>Median end-to-end latency</span><strong>{activity?.latency_ms.p50 != null ? `${Math.round(activity.latency_ms.p50).toLocaleString()} ms` : overview.isError ? "Unavailable" : "—"}</strong><small>{activity?.latency_ms.samples ?? 0} measured requests</small></section>
      <section><span>Quality-scored comparisons</span><strong>{comparison ? comparison.paired_samples.toLocaleString() : savings.isError ? "Unavailable" : "…"}</strong><small>{comparison?.joint_wins ?? 0} recorded quality, cost, and latency wins</small></section>
    </div>
    <section className="overview-evidence" aria-labelledby="overview-trend-title"><div className="overview-evidence-head"><div><span className="eyebrow">OBSERVED ACTIVITY</span><h2 id="overview-trend-title">See the system in motion.</h2><p>Switch measures to inspect actual requests and outcomes over time.</p></div><div className="overview-measures" role="group" aria-label="Choose chart measure">{measures.map((item) => <button key={item.value} type="button" className={metric === item.value ? "is-selected" : ""} onClick={() => setMetric(item.value)}>{item.label}</button>)}</div></div><div className="overview-trend" role="img" aria-label={`${measures.find((item) => item.value === metric)?.label} over the last 30 days`}>{values.length ? <ResponsiveContainer width="100%" height="100%"><LineChart data={values} margin={{ top: 20, right: 18, left: 0, bottom: 6 }}><CartesianGrid stroke="#53356e" strokeDasharray="3 7" vertical={false} /><XAxis dataKey="date" tick={{ fill: "#bcb1d1", fontSize: 11 }} axisLine={false} tickLine={false} /><YAxis tick={{ fill: "#bcb1d1", fontSize: 11 }} axisLine={false} tickLine={false} width={48} /><Tooltip contentStyle={{ background: "#1e1130", border: "1px solid #8665a7", borderRadius: 12, color: "#fff" }} /><Line type="monotone" dataKey="value" stroke="#a880ff" strokeWidth={3} dot={{ fill: "#b68cff", r: 4 }} activeDot={{ r: 7 }} /></LineChart></ResponsiveContainer> : <p>{series.isPending ? "Loading recorded activity…" : series.isError ? "Activity could not be loaded." : "Run a request to start this chart."}</p>}</div></section>
    <section className="overview-modes" aria-labelledby="overview-modes-title"><div className="overview-evidence-head"><div><span className="eyebrow">PAIRED EVIDENCE</span><h2 id="overview-modes-title">How each mode compares.</h2><p>Positive savings favor NeuroRoute. These results are measurements, not guaranteed outcomes.</p></div><Link to="/app/analytics">View all comparisons <ArrowRight size={16} /></Link></div><div className="overview-mode-grid">{comparison?.by_mode.length ? comparison.by_mode.map((mode) => <article key={mode.mode}><span>{mode.mode}</span><strong>{mode.comparisons} {mode.comparisons === 1 ? "comparison" : "comparisons"}</strong><div><span>Latency saved</span><b className={mode.latency_saved_ms != null && mode.latency_saved_ms > 0 ? "is-positive" : ""}>{signed(mode.latency_saved_ms, " ms")}</b></div><div><span>Reference cost saved</span><b className={mode.cost_saved_usd_eq != null && mode.cost_saved_usd_eq > 0 ? "is-positive" : ""}>{signed(mode.cost_saved_usd_eq, " USD")}</b></div></article>) : <p className="overview-mode-empty">{savings.isPending ? "Loading comparisons…" : savings.isError ? "Comparison data could not be loaded." : "Run a paired evaluation to see measured differences by mode."}</p>}</div></section>
    <section className="overview-feature"><div className="overview-feature-copy"><div className="card-icon"><Activity size={21} /></div><span className="eyebrow">EXPLORE THE EXECUTION</span><h2>See why a route was chosen.</h2><p>Run text, image, or audio requests, then inspect the graph and each recorded step.</p><Button asChild variant="secondary"><Link to="/app/playground">Open Playground <ArrowRight size={17} /></Link></Button></div><img src="/media/neural-routing-hub.webp" alt="Connected neural routing paths" width="767" height="771" loading="lazy" /></section>
  </div>;
}

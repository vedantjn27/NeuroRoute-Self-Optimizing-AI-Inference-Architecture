import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { GitCompareArrows, X } from "lucide-react";
import { FormattedAnswer } from "@/components/formatted-answer";
import "@/comparison-viewer.css";

export interface ComparisonSide {
  label: string;
  provider?: string | null;
  model?: string | null;
  latency?: number | null;
  tokensIn?: number | null;
  tokensOut?: number | null;
  cost?: number | null;
  answer?: string | null;
}

const measurements: Array<{ key: "latency" | "tokensIn" | "tokensOut" | "cost"; label: string; unit: string; digits: number }> = [
  { key: "latency", label: "Latency", unit: "ms", digits: 0 },
  { key: "tokensIn", label: "Input tokens", unit: "", digits: 0 },
  { key: "tokensOut", label: "Output tokens", unit: "", digits: 0 },
  { key: "cost", label: "Reference cost", unit: " USD", digits: 6 },
];

function value(number: number | null | undefined, unit: string, digits = 0) {
  return number == null ? "Not reported" : `${number.toLocaleString(undefined, { maximumFractionDigits: digits })}${unit}`;
}

export function ComparisonViewer({ left, right }: { left: ComparisonSide; right: ComparisonSide }) {
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<"flow" | "metrics" | "answers">("flow");
  const trigger = useRef<HTMLButtonElement>(null);
  const close = useRef<HTMLButtonElement>(null);
  const dialog = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const previousOverflow = document.body.style.overflow;
    const returnFocus = trigger.current;
    document.body.style.overflow = "hidden";
    close.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
      if (event.key !== "Tab") return;
      const items = dialog.current?.querySelectorAll<HTMLElement>('button:not([disabled]), [tabindex="0"]');
      if (!items?.length) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (!first || !last) return;
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => { document.body.style.overflow = previousOverflow; window.removeEventListener("keydown", onKeyDown); returnFocus?.focus(); };
  }, [open]);

  return <>
    <button ref={trigger} type="button" className="trace-comparison-trigger" onClick={() => setOpen(true)}><GitCompareArrows size={17} /> View comparison graph</button>
    {open && createPortal(<div ref={dialog} className="comparison-view" role="dialog" aria-modal="true" aria-labelledby="comparison-title">
      <header className="comparison-header"><div><span className="trace-kicker">ROUTING COMPARISON</span><h2 id="comparison-title">Two runs, one input</h2><p>All values below come from the selected recorded runs.</p></div><button ref={close} type="button" onClick={() => setOpen(false)}><X size={18} /> Back to comparison</button></header>
      <nav className="comparison-tabs" aria-label="Comparison views">
        {([ ["flow", "Routing graph"], ["metrics", "Metric differences"], ["answers", "Answers"] ] as const).map(([id, label]) => <button key={id} type="button" aria-current={tab === id ? "page" : undefined} className={tab === id ? "is-active" : ""} onClick={() => setTab(id)}>{label}</button>)}
      </nav>
      <main className="comparison-content">
        {tab === "flow" && <div className="comparison-flow-scroll"><svg className="comparison-flow" viewBox="0 0 1000 410" preserveAspectRatio="xMidYMid meet" role="img" aria-label="One input branches to two recorded models and their outcomes">
          <defs><linearGradient id="comparisonLeft" x1="0" x2="1"><stop stopColor="#8f72e8" /><stop offset="1" stopColor="#63d8d2" /></linearGradient><linearGradient id="comparisonRight" x1="0" x2="1"><stop stopColor="#9a69df" /><stop offset="1" stopColor="#f2a874" /></linearGradient></defs>
          <path className="comparison-wire left" d="M 170 205 C 270 205, 210 85, 345 85" /><path className="comparison-wire right" d="M 170 205 C 270 205, 210 325, 345 325" />
          <path className="comparison-wire bridge left" d="M 590 85 C 640 85, 670 85, 720 85" /><path className="comparison-wire bridge right" d="M 590 325 C 640 325, 670 325, 720 325" />
          <path className="comparison-wire left" d="M 870 85 C 950 85, 900 205, 970 205" /><path className="comparison-wire right" d="M 870 325 C 950 325, 900 205, 970 205" />
          <rect className="comparison-flow-card input" x="20" y="160" width="150" height="90" rx="16" /><text x="40" y="194" className="comparison-flow-kicker">SAME INPUT</text><text x="40" y="221">Request</text>
          {[left, right].map((side, index) => { const y = index === 0 ? 40 : 280; return <g key={side.label}><rect className={index === 0 ? "comparison-flow-card left" : "comparison-flow-card right"} x="345" y={y} width="245" height="90" rx="16" /><text className="comparison-flow-kicker" x="365" y={y + 28}>{side.label.toUpperCase().slice(0, 23)}</text><text x="365" y={y + 55}>{(side.provider ?? "Provider unavailable").slice(0, 22)}</text><text className="comparison-flow-small" x="365" y={y + 75}>{(side.model ?? "Model unavailable").slice(0, 31)}</text><rect className={index === 0 ? "comparison-flow-card left" : "comparison-flow-card right"} x="720" y={y} width="150" height="90" rx="16" /><text className="comparison-flow-kicker" x="738" y={y + 28}>OUTCOME</text><text x="738" y={y + 53}>{value(side.latency, " ms")}</text><text className="comparison-flow-small" x="738" y={y + 75}>{value(side.cost, " USD", 5)}</text></g>; })}
          <circle cx="971" cy="205" r="12" fill="#a97add" /><text x="914" y="242" className="comparison-flow-small">Compare</text>
        </svg><div className="comparison-mobile-flow"><div className="comparison-mobile-input">Same input · Request</div><div className="comparison-mobile-branches">{[left, right].map((side, index) => <article key={side.label} className={index === 0 ? "left" : "right"}><span>{side.label}</span><strong>{side.provider ?? "Provider unavailable"}</strong><small>{side.model ?? "Model unavailable"}</small><div>Latency: {value(side.latency, " ms")}</div><div>Reference cost: {value(side.cost, " USD", 5)}</div></article>)}</div><div className="comparison-mobile-end">Compare outcomes</div></div></div>}
        {tab === "metrics" && <div className="comparison-metrics">{measurements.map(({ key, label, unit, digits }) => { const a = left[key]; const b = right[key]; const max = Math.max(a ?? 0, b ?? 0, 0.000001); return <section key={key}><h3>{label}</h3><div><span>{left.label}</span><div className="comparison-bar-track"><i className="comparison-bar-left" style={{ width: `${a == null ? 0 : a / max * 100}%` }} /></div><strong>{value(a, unit, digits)}</strong></div><div><span>{right.label}</span><div className="comparison-bar-track"><i className="comparison-bar-right" style={{ width: `${b == null ? 0 : b / max * 100}%` }} /></div><strong>{value(b, unit, digits)}</strong></div>{a != null && b != null && <p>Difference: {value(Math.abs(a - b), unit, digits)} · {a === b ? "equal" : a < b ? left.label : right.label} recorded the lower value</p>}</section>; })}</div>}
        {tab === "answers" && <div className="comparison-answers">{[left, right].map((side) => <article key={side.label}><span className="trace-kicker">{side.label}</span><h3>{side.provider ?? "Provider unavailable"} · {side.model ?? "Model unavailable"}</h3>{side.answer ? <FormattedAnswer text={side.answer} /> : <p>No answer was recorded.</p>}</article>)}</div>}
      </main>
    </div>, document.body)}
  </>;
}

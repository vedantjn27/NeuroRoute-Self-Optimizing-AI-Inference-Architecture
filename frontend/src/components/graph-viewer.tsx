import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Network, Pause, Play, RotateCcw, X } from "lucide-react";

import { ExecutionGraph } from "@/components/execution-graph";
import type { PlanVersion, TraceNode } from "@/lib/traces";
import { graphLayers } from "@/lib/traces";
import "@/graph-viewer.css";

export function GraphViewer({
  plan,
  attempts,
  label = "View graph",
  backLabel = "Back to Playground",
}: {
  plan: PlanVersion;
  attempts: TraceNode[];
  label?: string;
  backLabel?: string;
}) {
  const [open, setOpen] = useState(false);
  const [simulationStep, setSimulationStep] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const observedOrder = [...new Set(attempts.map((item) => item.node_id))];
  const plannedOrder = graphLayers(plan).flat().map((node) => node.node_id);
  const sequence = ["__request_boundary", ...observedOrder, ...plannedOrder.filter((id) => !observedOrder.includes(id)), "__output_boundary"];
  const visibleNodeIds = simulationStep == null ? undefined : new Set(sequence.slice(0, simulationStep));
  const closeRef = useRef<HTMLButtonElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const previousOverflow = document.body.style.overflow;
    const trigger = triggerRef.current;
    document.body.style.overflow = "hidden";
    closeRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
      if (event.key !== "Tab") return;
      const focusable = dialogRef.current?.querySelectorAll<HTMLElement>(
        'button:not([disabled]), summary, a[href], [tabindex="0"]',
      );
      if (!focusable?.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (!first || !last) return;
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", onKeyDown);
      trigger?.focus();
    };
  }, [open]);
  useEffect(() => {
    if (!open || !playing || simulationStep == null) return;
    if (simulationStep >= sequence.length) return;
    const timer = window.setTimeout(() => setSimulationStep((step) => step == null ? 1 : step + 1), 950);
    return () => window.clearTimeout(timer);
  }, [open, playing, simulationStep, sequence.length]);

  return (
    <>
      <button ref={triggerRef} type="button" className="play-graph-trigger" onClick={() => setOpen(true)}>
        <Network size={16} aria-hidden="true" /> {label}
      </button>
      {open && createPortal(
        <div ref={dialogRef} className="play-graph-view" role="dialog" aria-modal="true" aria-labelledby="play-graph-title">
          <header className="play-graph-view-header">
            <div>
              <span className="play-overline">EXECUTION ROUTE</span>
              <h2 id="play-graph-title">Graph visualization</h2>
              <p>{plan.nodes.length} {plan.nodes.length === 1 ? "node" : "nodes"} · version {plan.version}</p>
            </div>
            <div className="play-graph-actions">
              {simulationStep == null ? <button type="button" className="play-graph-close" onClick={() => { setSimulationStep(1); setPlaying(true); }}><Play size={17} /> Run simulation</button> : <><span className="play-graph-progress" aria-live="polite">Step {simulationStep} of {sequence.length}: {sequence[Math.min(simulationStep - 1, sequence.length - 1)]?.replaceAll("_", " ")}</span><button type="button" className="play-graph-close" onClick={() => { if (simulationStep >= sequence.length) { setSimulationStep(1); setPlaying(true); } else setPlaying((value) => !value); }}>{playing && simulationStep < sequence.length ? <Pause size={17} /> : <Play size={17} />}{simulationStep >= sequence.length ? "Replay" : playing ? "Pause" : "Play"}</button><button type="button" className="play-graph-close" onClick={() => { setSimulationStep(1); setPlaying(true); }}><RotateCcw size={17} /> Restart</button><button type="button" className="play-graph-close" onClick={() => { setSimulationStep(null); setPlaying(false); }}>Full graph</button></>}
              <button ref={closeRef} type="button" className="play-graph-close" onClick={() => { setOpen(false); setPlaying(false); setSimulationStep(null); }}>
              <X size={18} aria-hidden="true" /> {backLabel}
              </button>
            </div>
          </header>
          <main className="play-graph-view-content">
            <ExecutionGraph plan={plan} attempts={attempts} visibleNodeIds={visibleNodeIds} />
          </main>
        </div>,
        document.body,
      )}
    </>
  );
}

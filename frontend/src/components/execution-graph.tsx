import { useEffect, useMemo, useRef, useState } from "react";
import type { PlanNode, PlanVersion, TraceNode } from "@/lib/traces";
import { graphLayers } from "@/lib/traces";

const CARD_W = 196;
const CARD_H = 92;
const ROW_H = 150;
const CANVAS_W = 900;
const REQUEST_ID = "__request_boundary";
const OUTPUT_ID = "__output_boundary";

function displayType(type: string) {
  return type.replaceAll("_", " ");
}

function displayName(id: string) {
  if (id.startsWith("estimate_")) return "Model analysis";
  if (id === "query_embedding") return "Query embedding";
  if (id.startsWith("verify_")) return "Verification";
  return displayType(id);
}

export function ExecutionGraph({
  plan,
  attempts,
  visibleNodeIds,
}: {
  plan: PlanVersion;
  attempts: TraceNode[];
  visibleNodeIds?: Set<string>;
}) {
  const [selected, setSelected] = useState<string | null>(null);
  const graphArea = useRef<HTMLDivElement>(null);
  const [bounds, setBounds] = useState({ width: CANVAS_W, height: 620 });
  useEffect(() => {
    const area = graphArea.current;
    if (!area) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setBounds({ width: entry.contentRect.width, height: entry.contentRect.height });
    });
    observer.observe(area);
    return () => observer.disconnect();
  }, []);
  const layout = useMemo(() => {
    const layers = graphLayers(plan);
    const plannedIds = new Set(plan.nodes.map((node) => node.node_id));
    const observed = [...new Map(attempts.filter((item) => !plannedIds.has(item.node_id)).map((item) => [item.node_id, item])).values()];
    const route = [REQUEST_ID, ...layers.flat().map((node) => node.node_id), OUTPUT_ID];
    const width = Math.max(600, bounds.width - 20);
    const columns = Math.min(3, route.length, Math.max(2, Math.floor(width / 250)));
    const routeRows = Math.ceil(route.length / columns);
    const observedColumns = Math.min(3, observed.length);
    const observedRows = observed.length ? Math.ceil(observed.length / observedColumns) : 0;
    const observedHeight = observedRows * 114;
    const contentHeight = observedHeight + routeRows * ROW_H + 36;
    const height = Math.max(330, bounds.height - 20, contentHeight);
    const top = Math.max(22, (height - contentHeight) / 2);
    const positions = new Map<string, { x: number; y: number }>();
    observed.forEach((node, index) => {
      const row = Math.floor(index / observedColumns);
      const count = Math.min(observedColumns, observed.length - row * observedColumns);
      const column = index - row * observedColumns;
      const slot = width / count;
      positions.set(node.node_id, { x: slot * (column + 0.5) - CARD_W / 2, y: top + row * 114 });
    });
    route.forEach((id, index) => {
      const row = Math.floor(index / columns);
      const column = index - row * columns;
      const slot = width / columns;
      const visualColumn = row % 2 ? columns - 1 - column : column;
      positions.set(id, { x: slot * (visualColumn + 0.5) - CARD_W / 2, y: top + observedHeight + row * ROW_H });
    });
    const edges: Array<{ from: string; to: string; supporting: boolean }> = [];
    for (const node of observed) edges.push({ from: REQUEST_ID, to: node.node_id, supporting: true });
    for (const node of plan.nodes) {
      if (node.dependencies.length) {
        for (const dep of node.dependencies) edges.push({ from: dep, to: node.node_id, supporting: false });
      } else {
        edges.push({ from: REQUEST_ID, to: node.node_id, supporting: false });
        for (const prior of observed) edges.push({ from: prior.node_id, to: node.node_id, supporting: true });
      }
    }
    if (plannedIds.has(plan.output_node)) edges.push({ from: plan.output_node, to: OUTPUT_ID, supporting: false });
    return {
      positions,
      nodes: [
        { node_id: REQUEST_ID, type: "request", dependencies: [] },
        ...observed.map((item) => ({ node_id: item.node_id, type: item.type, dependencies: [] })),
        ...plan.nodes,
        { node_id: OUTPUT_ID, type: attempts.length ? "run outcome" : "planned output", dependencies: [plan.output_node] },
      ] as PlanNode[],
      observedIds: new Set(observed.map((item) => item.node_id)),
      edges,
      width,
      height,
    };
  }, [plan, attempts, bounds.width, bounds.height]);
  const scale = Math.min(1, (bounds.width - 24) / layout.width, (bounds.height - 24) / layout.height);
  const current =
    layout.nodes.find((node) => node.node_id === selected && (!visibleNodeIds || visibleNodeIds.has(node.node_id))) ?? (visibleNodeIds ? [...layout.nodes].reverse().find((node) => visibleNodeIds.has(node.node_id)) : plan.nodes[0]) ?? layout.nodes[0];
  const nodeAttempts = attempts.filter(
    (item) => item.node_id === current?.node_id,
  );

  return (
    <div className="trace-graph-block">
      <div
        ref={graphArea}
        className="trace-graph-scroll"
        role="region"
        aria-label="Execution graph"
      >
        <div className="trace-graph-fit" style={{ width: layout.width * scale, height: layout.height * scale }}><div
          className="trace-graph"
          style={{ width: layout.width, height: layout.height, transform: `scale(${scale})`, transformOrigin: "top left" }}
        >
          <svg
            className="trace-graph-wires"
            width={layout.width}
            height={layout.height}
            aria-hidden="true"
          >
            {[...layout.edges.filter((edge) => !edge.supporting), ...layout.edges.filter((edge) => edge.supporting)].filter((edge) => !visibleNodeIds || (visibleNodeIds.has(edge.from) && visibleNodeIds.has(edge.to))).map(({ from, to, supporting }, index) => {
              const a = layout.positions.get(from);
              const b = layout.positions.get(to);
              if (!a || !b) return null;
              const centerAX = a.x + CARD_W / 2;
              const centerAY = a.y + CARD_H / 2;
              const centerBX = b.x + CARD_W / 2;
              const centerBY = b.y + CARD_H / 2;
              const horizontal = Math.abs(centerBX - centerAX) > Math.abs(centerBY - centerAY) * 1.3;
              const right = centerBX > centerAX;
              const down = centerBY > centerAY;
              const x1 = horizontal ? a.x + (right ? CARD_W : 0) : centerAX;
              const y1 = horizontal ? centerAY : a.y + (down ? CARD_H : 0);
              const x2 = horizontal ? b.x + (right ? 0 : CARD_W) : centerBX;
              const y2 = horizontal ? centerBY : b.y + (down ? 0 : CARD_H);
              const bend = supporting ? -34 : 0;
              const path = horizontal
                ? `M ${x1} ${y1} C ${(x1 + x2) / 2} ${y1 + bend}, ${(x1 + x2) / 2} ${y2 + bend}, ${x2} ${y2}`
                : `M ${x1} ${y1} C ${x1 + (supporting ? 32 : 0)} ${(y1 + y2) / 2}, ${x2 + (supporting ? 32 : 0)} ${(y1 + y2) / 2}, ${x2} ${y2}`;
              return (
                <path
                  key={`${from}-${to}-${index}`}
                  className={supporting ? "is-supporting" : undefined}
                  d={path}
                />
              );
            })}
          </svg>
          {layout.nodes.filter((node) => !visibleNodeIds || visibleNodeIds.has(node.node_id)).map((node) => {
            const position = layout.positions.get(node.node_id)!;
            const records = attempts.filter(
              (item) => item.node_id === node.node_id,
            );
            const last = records.at(-1);
            return (
              <button
                key={node.node_id}
                type="button"
                className={`trace-graph-node ${current?.node_id === node.node_id ? "is-selected" : ""} ${layout.observedIds.has(node.node_id) ? "is-observed" : ""} ${node.node_id === REQUEST_ID || node.node_id === OUTPUT_ID ? "is-boundary" : ""} is-${last?.status ?? "planned"}`}
                style={{
                  left: position.x,
                  top: position.y,
                  width: CARD_W,
                  height: CARD_H,
                }}
                onClick={() => setSelected(node.node_id)}
                aria-pressed={current?.node_id === node.node_id}
              >
                <span className="trace-graph-type">
                  {layout.observedIds.has(node.node_id) ? "OBSERVED CALL" : node.node_id === REQUEST_ID || node.node_id === OUTPUT_ID ? "DISPLAY STAGE" : "PLANNED STEP"}
                </span>
                <strong>{node.node_id === REQUEST_ID ? "Request" : node.node_id === OUTPUT_ID ? attempts.length ? "Run outcome" : "Planned output" : displayName(node.node_id)}</strong>
                <small>
                  {last?.provider && last.provider !== "internal" ? `${last.provider} · ` : ""}
                  {last?.status ?? (node.node_id === REQUEST_ID || node.node_id === OUTPUT_ID ? "" : "planned")}
                  {records.length > 1 ? ` · ${records.length} attempts` : ""}
                </small>
              </button>
            );
          })}
        </div></div>
      </div>
      <div className="trace-graph-legend" aria-label="Graph legend"><span><i className="is-route" aria-hidden="true" /> Planned route</span><span><i className="is-support" aria-hidden="true" /> Supporting call</span><span>Request and outcome are display stages.</span></div>
      {current && <NodeInspector node={current} attempts={nodeAttempts} />}
    </div>
  );
}

function NodeInspector({
  node,
  attempts,
}: {
  node: PlanNode;
  attempts: TraceNode[];
}) {
  return (
    <div className="trace-node-inspector">
      <div>
        <span className="trace-kicker">SELECTED NODE</span>
        <h3>{node.node_id === REQUEST_ID ? "Request" : node.node_id === OUTPUT_ID ? "Outcome" : displayType(node.type)}</h3>
      </div>
      <dl className="trace-node-fields">
        <div><dt>Name</dt><dd>{node.node_id === REQUEST_ID ? "Request" : node.node_id === OUTPUT_ID ? "Outcome" : displayName(node.node_id)}</dd></div>
        <div><dt>Depends on</dt><dd>{node.dependencies.length ? node.dependencies.map(displayName).join(", ") : "none"}</dd></div>
        {node.reason && <div><dt>Reason</dt><dd>{node.reason}</dd></div>}
      </dl>
      {node.candidates?.length ? (
        <details className="trace-node-candidates">
          <summary>Candidates <span>{node.candidates.length}</span></summary>
          <ol>
            {node.candidates.map((item, index) => (
              <li key={`${item.provider}-${item.model_id}-${index}`}>
                <span>{item.provider}</span>
                <strong>{item.model_id}</strong>
              </li>
            ))}
          </ol>
        </details>
      ) : null}
      {attempts.length ? (
        <div className="trace-node-attempts">
          {attempts.map((attempt, index) => (
            <div
              key={`${attempt.node_id}-${attempt.attempt ?? index}-${index}`}
            >
              <strong>
                Attempt {attempt.attempt ?? index + 1} · {attempt.status}
              </strong>
              <span>
                {attempt.provider && attempt.provider !== "internal"
                  ? `${attempt.provider} / ${attempt.model_id ?? "unknown model"}`
                  : (attempt.provider ?? "Internal")}
              </span>
              <span>
                {attempt.latency_ms == null
                  ? "Latency unknown"
                  : `${Math.round(attempt.latency_ms)} ms`}
              </span>
              {(attempt.tokens_in != null || attempt.tokens_out != null) && <span>Tokens: {attempt.tokens_in ?? "Unknown"} in / {attempt.tokens_out ?? "Unknown"} out</span>}
              {attempt.cost_usd_eq != null && <span>Reference cost: {attempt.cost_usd_eq.toFixed(6)} USD</span>}
              {attempt.error?.code && <span>{attempt.error.http_status ? `Provider HTTP ${attempt.error.http_status}` : "Provider call failed"}: {attempt.error.code.replaceAll("_", " ")}</span>}
            </div>
          ))}
        </div>
      ) : (
        <p>{node.node_id === REQUEST_ID || node.node_id === OUTPUT_ID ? "This is a visual boundary for the route." : "No execution attempt recorded for this step."}</p>
      )}
    </div>
  );
}

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ExecutionGraph } from "@/components/execution-graph";
import type { PlanVersion, TraceNode } from "@/lib/traces";

describe("execution graph", () => {
  it("shows recorded supporting calls alongside planned nodes", () => {
    const plan: PlanVersion = {
      version: 2,
      output_node: "verify_1",
      edges: [["generate", "verify_1"]],
      nodes: [
        { node_id: "generate", type: "generate", dependencies: [] },
        { node_id: "verify_1", type: "verify_llm", dependencies: ["generate"] },
      ],
    };
    const attempts: TraceNode[] = [
      { node_id: "estimate_0", type: "generate", status: "ok", provider: "groq" },
      { node_id: "query_embedding", type: "embed_query", status: "ok", provider: "gemini" },
      { node_id: "generate", type: "generate", status: "ok", provider: "groq" },
      { node_id: "verify_1", type: "verify_llm", status: "ok", provider: "gemini" },
    ];
    const html = renderToStaticMarkup(<ExecutionGraph plan={plan} attempts={attempts} />);
    expect(html).toContain("Model analysis");
    expect(html).toContain("Query embedding");
    expect(html).toContain("Verification");
    expect(html).toContain("is-supporting");
  });
});

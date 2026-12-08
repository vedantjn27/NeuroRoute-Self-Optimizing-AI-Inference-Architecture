import { afterEach, describe, expect, it, vi } from "vitest";
import {
  compareText,
  graphLayers,
  listTraceEvents,
  listTraces,
  replayTrace,
  type PlanVersion,
} from "@/lib/traces";

afterEach(() => vi.unstubAllGlobals());

describe("execution graph", () => {
  it("places nodes after their dependencies, including a merge", () => {
    const plan: PlanVersion = {
      version: 1,
      output_node: "answer",
      edges: [
        ["lookup", "answer"],
        ["retrieve", "answer"],
      ],
      nodes: [
        {
          node_id: "answer",
          type: "generate",
          dependencies: ["lookup", "retrieve"],
        },
        { node_id: "lookup", type: "cache_lookup", dependencies: [] },
        { node_id: "retrieve", type: "retrieve", dependencies: [] },
      ],
    };
    expect(
      graphLayers(plan).map((layer) => layer.map((node) => node.node_id)),
    ).toEqual([["lookup", "retrieve"], ["answer"]]);
  });
});

describe("trace API", () => {
  it("uses tenant-scoped trace routes and forwards the key", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ items: [], offset: 0, next_offset: null }),
          { status: 200 },
        ),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ items: [], last_sequence: 0 }), {
          status: 200,
        }),
      );
    vi.stubGlobal("fetch", fetchMock);
    await listTraces("secret", 4, "failed");
    await listTraceEvents("secret", "trace/one", 0);
    expect(fetchMock.mock.calls[0]![0]).toContain(
      "/v1/traces?offset=4&limit=4&status=failed",
    );
    expect(fetchMock.mock.calls[1]![0]).toContain(
      "/v1/traces/trace%2Fone/events?after=0&limit=100",
    );
    expect(fetchMock.mock.calls[0]![1].headers.get("Authorization")).toBe(
      "Bearer secret",
    );
  });

  it("replays with an empty body and sends comparison text to the live endpoint", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ trace_id: "new" }), { status: 200 }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ status: "unjudged" }), { status: 200 }),
      );
    vi.stubGlobal("fetch", fetchMock);
    await replayTrace("secret", "old");
    await compareText("secret", "Why?", {});
    expect(fetchMock.mock.calls[0]![0]).toContain("/v1/traces/old/replay");
    expect(JSON.parse(fetchMock.mock.calls[0]![1].body)).toEqual({});
    expect(fetchMock.mock.calls[1]![0]).toContain("/v1/compare");
    expect(JSON.parse(fetchMock.mock.calls[1]![1].body)).toEqual({
      text: "Why?",
      policy: {},
    });
  });
});

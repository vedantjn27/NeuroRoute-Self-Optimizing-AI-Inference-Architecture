import { afterEach, describe, expect, it, vi } from "vitest";

import {
  listTextModels,
  previewInference,
  runInference,
  streamInference,
  submitFeedback,
  type InferenceInput,
} from "@/lib/inference";

const textInput: InferenceInput = {
  kind: "text",
  text: "Explain a circuit breaker.",
  policy: {},
  stream: false,
};

afterEach(() => vi.unstubAllGlobals());

describe("inference transport", () => {
  it("sends text as strict JSON with bearer auth", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          trace_id: "trace-a",
          status: "ok",
          answer: "Answer",
        }),
        { status: 200 },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    await runInference("user-key", textInput);
    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, options] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/infer");
    expect(options.headers).toMatchObject({
      Authorization: "Bearer user-key",
      "Content-Type": "application/json",
    });
    expect(JSON.parse(options.body as string)).toEqual({
      text: textInput.text,
      policy: {},
      stream: false,
    });
  });

  it("includes selected knowledge documents in text inference", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        new Response(JSON.stringify({ trace_id: "kb-trace" }), { status: 200 }),
      );
    vi.stubGlobal("fetch", fetchMock);
    await runInference("user-key", {
      ...textInput,
      docIds: ["doc-a", "doc-b"],
      searchKnowledge: true,
    });
    const options = fetchMock.mock.calls[0]![1] as RequestInit;
    const body = JSON.parse(options.body as string);
    expect(body.search_knowledge).toBe(true);
    expect(body.doc_ids).toEqual([
      "doc-a",
      "doc-b",
    ]);
  });

  it("leaves knowledge scope automatic for an ordinary text request", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ trace_id: "direct" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await runInference("user-key", textInput);
    const body = JSON.parse((fetchMock.mock.calls[0]![1] as RequestInit).body as string);
    expect(body.search_knowledge).toBeUndefined();
    expect(body.doc_ids).toBeUndefined();
  });

  it("sends provider, cost, abstention, and device policy without changing media transport", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ trace_id: "policy-trace" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const policy = { max_cost_usd_eq: 0.001, abstain_below: 0.7, allow_providers: ["groq"], deny_providers: ["openrouter"], device_profile: { battery_pct: 18, network: "poor" as const, thermal: "hot" as const, local_models: [] } };
    await runInference("user-key", { ...textInput, policy });
    const body = JSON.parse(fetchMock.mock.calls[0]![1].body as string);
    expect(body.policy).toEqual(policy);
  });

  it("sends feedback comments to the backend", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ trace_id: "trace-a", rating: "up" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await submitFeedback("user-key", "trace-a", "up", "  Clear explanation  ");
    expect(JSON.parse(fetchMock.mock.calls[0]![1].body as string)).toEqual({ trace_id: "trace-a", rating: "up", comment: "Clear explanation" });
  });

  it("sends media as multipart without setting a boundary header", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ dry_run: true, plan: { nodes: [] } }), {
        status: 200,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const file = new File(
      [new Uint8Array([0x89, 0x50, 0x4e, 0x47])],
      "scan.png",
      { type: "application/octet-stream" },
    );
    await previewInference("user-key", {
      kind: "image",
      text: "",
      file,
      policy: { mode: "accuracy" },
      stream: false,
    });
    const [url, options] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/plan");
    expect(options.headers).not.toHaveProperty("Content-Type");
    const form = options.body as FormData;
    expect((form.get("image") as File).type).toBe("image/png");
    expect(form.get("text")).toBe("");
    expect(JSON.parse(form.get("policy") as string)).toEqual({
      mode: "accuracy",
    });
  });

  it("reassembles split SSE events and uses the final done payload", async () => {
    const payload = [
      'event: node_started\r\ndata: {"node_id":"answer"}\r\n\r\n',
      'event: token\r\ndata: {"node_id":"answer","text":"hé"}\r\n\r\n',
      'event: done\r\ndata: {"trace_id":"trace-b","status":"ok","answer":"hé"}\r\n\r\n',
    ].join("");
    const bytes = new TextEncoder().encode(payload);
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (let offset = 0; offset < bytes.length; offset += 7)
          controller.enqueue(bytes.slice(offset, offset + 7));
        controller.close();
      },
    });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(stream, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        }),
      ),
    );
    const events: string[] = [];
    const result = await streamInference(
      "user-key",
      { ...textInput, stream: true },
      (event) => events.push(event.event),
    );
    expect(events).toEqual(["node_started", "token", "done"]);
    expect(result.answer).toBe("hé");
  });

  it("streams audio as multipart with the backend's accepted M4A type", async () => {
    const payload =
      'event: done\r\ndata: {"trace_id":"trace-audio","status":"ok","answer":"Transcribed"}\r\n\r\n';
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(payload));
        controller.close();
      },
    });
    const fetchMock = vi
      .fn()
      .mockResolvedValue(new Response(stream, { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const file = new File(
      [new Uint8Array([0, 0, 0, 20, 0x66, 0x74, 0x79, 0x70])],
      "speech.m4a",
      { type: "audio/m4a" },
    );
    const result = await streamInference(
      "user-key",
      { kind: "audio", text: "", file, policy: {}, stream: true },
      () => undefined,
    );
    const [url, options] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/infer/stream");
    expect(options.headers).not.toHaveProperty("Content-Type");
    expect((options.body as FormData).get("stream")).toBe("true");
    expect(((options.body as FormData).get("audio") as File).type).toBe(
      "audio/mp4",
    );
    expect(result.answer).toBe("Transcribed");
  });

  it("surfaces a backend SSE error instead of treating the stream as success", async () => {
    const payload =
      'event: error\r\ndata: {"code":"provider_unavailable","message":"Inference could not complete.","trace_id":"trace-c"}\r\n\r\n';
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(payload));
        controller.close();
      },
    });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(stream, { status: 200 })),
    );
    await expect(
      streamInference(
        "user-key",
        { ...textInput, stream: true },
        () => undefined,
      ),
    ).rejects.toMatchObject({
      code: "provider_unavailable",
      traceId: "trace-c",
    });
  });

  it("paginates discovered models and removes disabled or fallback-only choices", async () => {
    const pages = [
      {
        items: [
          {
            id: "a",
            provider: "groq",
            model_id: "model-a",
            available: true,
            enabled: true,
            capabilities: ["text"],
            fallback_only: false,
          },
        ],
        total: 2,
      },
      {
        items: [
          {
            id: "b",
            provider: "openrouter",
            model_id: "model-b",
            available: true,
            enabled: true,
            capabilities: ["text"],
            fallback_only: true,
          },
        ],
        total: 2,
      },
    ];
    const fetchMock = vi
      .fn()
      .mockImplementation(() =>
        Promise.resolve(
          new Response(JSON.stringify(pages.shift()), { status: 200 }),
        ),
      );
    vi.stubGlobal("fetch", fetchMock);
    const models = await listTextModels("user-key");
    expect(models.map((model) => model.id)).toEqual(["a"]);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});

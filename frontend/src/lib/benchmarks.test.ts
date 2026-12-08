import { afterEach, describe, expect, it, vi } from "vitest";
import {
  changeBenchmarkState,
  createBenchmark,
  getBenchmark,
  listBenchmarks,
  uploadBenchmark,
  validHuggingFaceDataset,
} from "@/lib/benchmarks";

afterEach(() => vi.unstubAllGlobals());

describe("benchmark transport", () => {
  it("submits inline data and reads tenant-scoped run routes", async () => {
    const fetchMock = vi
      .fn()
      .mockImplementation(
        async () =>
          new Response(JSON.stringify({ run_id: "run-1", items: [] }), {
            status: 200,
          }),
      );
    vi.stubGlobal("fetch", fetchMock);
    await createBenchmark("user-key", {
      items: [{ text: "Question", expected: "Answer", category: "factual" }],
      modes: ["eco", "balanced"],
      judge_strategy: "ground_truth",
    });
    await listBenchmarks("user-key");
    await getBenchmark("user-key", "run/1", 50);
    await changeBenchmarkState("user-key", "run/1", "pause");
    expect(fetchMock.mock.calls[0]![0]).toContain("/v1/benchmarks");
    expect(JSON.parse(fetchMock.mock.calls[0]![1].body)).toMatchObject({
      modes: ["eco", "balanced"],
      judge_strategy: "ground_truth",
    });
    expect(fetchMock.mock.calls[1]![0]).toContain("/v1/benchmarks?limit=50");
    expect(fetchMock.mock.calls[2]![0]).toContain(
      "/v1/benchmarks/run%2F1?offset=50&limit=50",
    );
    expect(fetchMock.mock.calls[3]![0]).toContain(
      "/v1/benchmarks/run%2F1/pause",
    );
    expect(fetchMock.mock.calls[0]![1].headers.get("Authorization")).toBe(
      "Bearer user-key",
    );
  });

  it("uploads JSONL as multipart with backend-supported type", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        new Response(JSON.stringify({ run_id: "run-2" }), { status: 202 }),
      );
    vi.stubGlobal("fetch", fetchMock);
    await uploadBenchmark(
      "user-key",
      new File(['{"text":"Question"}\n'], "items.jsonl", {
        type: "text/plain",
      }),
      ["balanced"],
    );
    const [url, options] = fetchMock.mock.calls[0]! as [string, RequestInit];
    expect(url).toBe("/api/v1/benchmarks/upload");
    expect(options.headers).not.toHaveProperty("Content-Type");
    expect(((options.body as FormData).get("file") as File).type).toBe(
      "application/x-ndjson",
    );
    expect((options.body as FormData).get("modes")).toBe("balanced");
  });

  it("validates the dataset identifier shape before submission", () => {
    expect(validHuggingFaceDataset("owner/dataset_name")).toBe(true);
    expect(validHuggingFaceDataset("https://example.com/data")).toBe(false);
  });
});

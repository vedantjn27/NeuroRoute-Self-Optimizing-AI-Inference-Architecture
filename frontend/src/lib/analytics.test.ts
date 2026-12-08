import { afterEach, describe, expect, it, vi } from "vitest";
import {
  displayMeasuredSum,
  getAnalyticsOverview,
  getAnalyticsSeries,
  getSavingsAnalytics,
} from "@/lib/analytics";

afterEach(() => vi.unstubAllGlobals());

describe("analytics contracts", () => {
  it("requests selected windows and metrics with the bearer key", async () => {
    const fetchMock = vi.fn().mockImplementation(async () =>
      new Response(JSON.stringify({ items: [] }), { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);
    await getAnalyticsOverview("user-key", 7);
    await getAnalyticsSeries("user-key", 90, "latency_ms", "hour");
    await getSavingsAnalytics("user-key", 30);
    expect(fetchMock.mock.calls[0]![0]).toContain(
      "/v1/analytics/overview?days=7",
    );
    expect(fetchMock.mock.calls[1]![0]).toContain(
      "/v1/analytics/timeseries?days=90&metric=latency_ms&interval=hour",
    );
    expect(fetchMock.mock.calls[2]![0]).toContain(
      "/v1/analytics/savings?days=30",
    );
    expect(fetchMock.mock.calls[0]![1].headers.get("Authorization")).toBe(
      "Bearer user-key",
    );
  });

  it("does not present an incomplete zero as measured consumption", () => {
    expect(displayMeasuredSum(0, false, 2, " USD")).toBe(
      "Unknown",
    );
    expect(displayMeasuredSum(0, true, 2, " USD")).toBe("0 USD");
    expect(displayMeasuredSum(0, true, 0, " USD")).toBe("Unknown");
    expect(displayMeasuredSum(1.25, false, 2, " USD")).toBe(
      "1.25 USD",
    );
  });
});

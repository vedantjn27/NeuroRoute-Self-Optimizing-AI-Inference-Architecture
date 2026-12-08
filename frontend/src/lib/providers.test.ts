import { afterEach, describe, expect, it, vi } from "vitest";
import { getAdminRuntime, updateProviderSettings } from "@/lib/admin";
import {
  getCatalogModels,
  getProviderHealth,
  patchModel,
  refreshModels,
} from "@/lib/providers";

afterEach(() => vi.unstubAllGlobals());

describe("provider and admin contracts", () => {
  it("paginates model discovery and reads provider health", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ items: [{ id: "a" }], total: 2, reason: null }),
          { status: 200 },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ items: [{ id: "b" }], total: 2, reason: null }),
          { status: 200 },
        ),
      )
      .mockResolvedValueOnce(new Response(JSON.stringify([]), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const catalog = await getCatalogModels("user-key");
    await getProviderHealth("user-key");
    expect(catalog.items.map((item) => item.id)).toEqual(["a", "b"]);
    expect(fetchMock.mock.calls[0]![0]).toContain(
      "/v1/models?offset=0&limit=200",
    );
    expect(fetchMock.mock.calls[1]![0]).toContain(
      "/v1/models?offset=1&limit=200",
    );
    expect(fetchMock.mock.calls[2]![0]).toContain("/v1/providers/health");
  });

  it("uses admin routes and versioned writes", async () => {
    const fetchMock = vi
      .fn()
      .mockImplementation(
        async () =>
          new Response(JSON.stringify({ version: 2 }), { status: 200 }),
      );
    vi.stubGlobal("fetch", fetchMock);
    await getAdminRuntime("admin-key");
    await patchModel("admin-key", "model/1", { enabled: false });
    await refreshModels("admin-key");
    await updateProviderSettings("admin-key", 1, { refresh_seconds: 60 });
    expect(fetchMock.mock.calls[1]![0]).toContain("/v1/models/model%2F1");
    expect(fetchMock.mock.calls[1]![1].method).toBe("PATCH");
    expect(fetchMock.mock.calls[2]![0]).toContain("/v1/admin/models/refresh");
    expect(JSON.parse(fetchMock.mock.calls[3]![1].body)).toEqual({
      version: 1,
      value: { refresh_seconds: 60 },
    });
  });

  it("surfaces the backend role denial for a user key", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          new Response(
            JSON.stringify({
              error: {
                code: "forbidden",
                message: "Administrator access is required.",
              },
            }),
            { status: 403 },
          ),
        ),
    );
    await expect(getAdminRuntime("user-key")).rejects.toMatchObject({
      status: 403,
      code: "forbidden",
    });
  });
});

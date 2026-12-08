import { afterEach, describe, expect, it, vi } from "vitest";
import {
  deleteDocument,
  documentMediaType,
  getKnowledgeJob,
  listDocuments,
  searchKnowledge,
  uploadDocument,
} from "@/lib/knowledge";

afterEach(() => vi.unstubAllGlobals());

describe("knowledge-base transport", () => {
  it("uploads a document with its backend media type and no manual multipart boundary", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        new Response(
          JSON.stringify({ document: { doc_id: "d" }, job: { job_id: "j" } }),
          { status: 202 },
        ),
      );
    vi.stubGlobal("fetch", fetchMock);
    const file = new File(["facts"], "notes.txt", {
      type: "application/octet-stream",
    });
    await uploadDocument("user-key", file);
    const [url, options] = fetchMock.mock.calls[0]! as [string, RequestInit];
    expect(url).toBe("/api/v1/kb/documents");
    expect(options.headers).toMatchObject({ Authorization: "Bearer user-key" });
    expect(options.headers).not.toHaveProperty("Content-Type");
    expect(((options.body as FormData).get("file") as File).type).toBe(
      "text/plain",
    );
    expect(documentMediaType(new File([""], "report.docx"))).toBe(
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    );
  });

  it("uses the document, job, search, and deletion routes", async () => {
    const fetchMock = vi
      .fn()
      .mockImplementation(
        async () =>
          new Response(JSON.stringify({ chunks: [] }), { status: 200 }),
      );
    vi.stubGlobal("fetch", fetchMock);
    await listDocuments("user-key", 50);
    await getKnowledgeJob("user-key", "job/1");
    await searchKnowledge("user-key", "exact ID", ["doc-1"], 5);
    await deleteDocument("user-key", "doc/1");
    expect(fetchMock.mock.calls[0]![0]).toContain(
      "/v1/kb/documents?offset=50&limit=50",
    );
    expect(fetchMock.mock.calls[1]![0]).toContain("/v1/jobs/job%2F1");
    expect(fetchMock.mock.calls[2]![0]).toContain("/v1/kb/search");
    expect(JSON.parse(fetchMock.mock.calls[2]![1].body)).toEqual({
      query: "exact ID",
      doc_ids: ["doc-1"],
      limit: 5,
    });
    expect(fetchMock.mock.calls[3]![0]).toContain("/v1/kb/documents/doc%2F1");
    expect(fetchMock.mock.calls[3]![1].method).toBe("DELETE");
  });
});

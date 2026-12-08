import {
  ApiClientError,
  apiBaseUrl,
  apiRequest,
  errorFromResponse,
} from "@/lib/api";

export interface KnowledgeDocument {
  doc_id: string;
  name: string;
  media_type: string;
  source_bytes: number;
  status: "queued" | "processing" | "ready" | "failed" | string;
  created_at: string;
  updated_at: string;
  chunk_count: number;
  reason?: string | null;
}

export interface KnowledgeJob {
  job_id: string;
  doc_id: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled" | string;
  progress: number;
  total_chunks: number | null;
  attempts: number;
  reason?: string | null;
}

export interface KnowledgeChunk {
  chunk_id: string;
  doc_id: string;
  source_name?: string;
  ordinal: number;
  text: string;
  score: number;
  score_type: string;
  retrieval_sources: string[];
}

export function documentMediaType(file: File) {
  const extension = file.name.split(".").pop()?.toLowerCase();
  const types: Record<string, string> = {
    txt: "text/plain",
    pdf: "application/pdf",
    docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  };
  const type = extension ? types[extension] : undefined;
  if (!type)
    throw new ApiClientError(
      "Use a TXT, PDF, or DOCX document.",
      0,
      "unsupported_document_type",
      null,
    );
  return type;
}

export const listDocuments = (key: string, offset = 0, signal?: AbortSignal) =>
  apiRequest<KnowledgeDocument[]>(
    `/v1/kb/documents?offset=${offset}&limit=50`,
    { key, signal },
  );

export const getKnowledgeJob = (
  key: string,
  jobId: string,
  signal?: AbortSignal,
) =>
  apiRequest<KnowledgeJob>(`/v1/jobs/${encodeURIComponent(jobId)}`, {
    key,
    signal,
  });

export async function uploadDocument(
  key: string,
  file: File,
  signal?: AbortSignal,
) {
  const type = documentMediaType(file);
  const form = new FormData();
  form.set("file", new File([file], file.name, { type }));
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl}/v1/kb/documents`, {
      method: "POST",
      headers: { Authorization: `Bearer ${key}`, Accept: "application/json" },
      body: form,
      signal,
      cache: "no-store",
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError")
      throw error;
    throw new ApiClientError(
      "Could not reach the NeuroRoute API.",
      0,
      "network_error",
      null,
    );
  }
  if (!response.ok) throw await errorFromResponse(response);
  return (await response.json()) as {
    document: KnowledgeDocument;
    job: KnowledgeJob;
  };
}

export const deleteDocument = (key: string, docId: string) =>
  apiRequest<{ deleted: true }>(
    `/v1/kb/documents/${encodeURIComponent(docId)}`,
    { method: "DELETE", key },
  );

export const searchKnowledge = (
  key: string,
  query: string,
  docIds: string[] | null,
  limit: number,
  signal?: AbortSignal,
) =>
  apiRequest<{ chunks: KnowledgeChunk[] }>("/v1/kb/search", {
    method: "POST",
    key,
    signal,
    body: { query, doc_ids: docIds?.length ? docIds : null, limit },
  });

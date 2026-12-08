import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  BookOpen,
  FileText,
  LoaderCircle,
  Search,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { useEffect, useRef, useState, type ChangeEvent, type DragEvent } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { ApiClientError } from "@/lib/api";
import {
  deleteDocument,
  documentMediaType,
  getKnowledgeJob,
  listDocuments,
  searchKnowledge,
  uploadDocument,
  type KnowledgeChunk,
  type KnowledgeJob,
} from "@/lib/knowledge";
import { useSession } from "@/lib/session";

import "@/knowledge.css";

function message(error: unknown) {
  return error instanceof ApiClientError
    ? error.message
    : error instanceof Error
      ? error.message
      : "The request could not be completed.";
}
function formatSize(bytes: number) {
  return bytes < 1024
    ? `${bytes} B`
    : bytes < 1024 * 1024
      ? `${(bytes / 1024).toFixed(1)} KB`
      : `${(bytes / 1024 / 1024).toFixed(2)} MB`;
}
function date(value: string) {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? "Unknown time"
    : parsed.toLocaleString();
}

export function KnowledgePage() {
  const { key } = useSession();
  const client = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [fileVersion, setFileVersion] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [uploadPending, setUploadPending] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadNotice, setUploadNotice] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [deletePending, setDeletePending] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(5);
  const [searchPending, setSearchPending] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [results, setResults] = useState<KnowledgeChunk[] | null>(null);
  const [searchScope, setSearchScope] = useState<string | null>(null);
  const searchAbort = useRef<AbortController | null>(null);

  const documents = useInfiniteQuery({
    queryKey: ["kb-documents", key],
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) => listDocuments(key!, pageParam, signal),
    getNextPageParam: (lastPage, pages) => lastPage.length === 50 ? pages.length * 50 : undefined,
    enabled: Boolean(key),
    refetchInterval: (item) =>
      item.state.data?.pages.some((page) => page.some(
        (doc) => doc.status === "queued" || doc.status === "processing",
      ))
        ? 5000
        : false,
  });
  const sourceDocuments = documents.data?.pages.flat() ?? [];
  const job = useQuery({
    queryKey: ["kb-job", key, jobId],
    queryFn: ({ signal }) => getKnowledgeJob(key!, jobId!, signal),
    enabled: Boolean(key && jobId),
    refetchInterval: (item) =>
      item.state.data &&
      ["done", "failed", "cancelled"].includes(item.state.data.status)
        ? false
        : 3000,
  });

  useEffect(() => {
    const status = job.data?.status;
    if (status !== "done" && status !== "failed" && status !== "cancelled")
      return;
    const timer = window.setTimeout(() => {
      void client.invalidateQueries({ queryKey: ["kb-documents", key] });
    }, 0);
    return () => window.clearTimeout(timer);
  }, [job.data?.status, client, key]);
  useEffect(() => () => searchAbort.current?.abort(), []);

  function chooseFile(event: ChangeEvent<HTMLInputElement>) {
    setFile(event.target.files?.[0] ?? null);
    setUploadError(null);
    setUploadNotice(null);
  }
  function dropFile(event: DragEvent<HTMLElement>) {
    event.preventDefault();
    setDragging(false);
    if (uploadPending) return;
    const candidate = event.dataTransfer.files[0];
    if (!candidate) return;
    try { documentMediaType(candidate); setFile(candidate); setUploadError(null); }
    catch (cause) { setUploadError(message(cause)); }
  }
  async function upload() {
    if (!key || !file || uploadPending) return;
    try {
      documentMediaType(file);
    } catch (cause) {
      setUploadError(message(cause));
      return;
    }
    setUploadPending(true);
    setUploadError(null);
    setUploadNotice(null);
    try {
      const result = await uploadDocument(key, file);
      setJobId(result.job.job_id);
      setUploadNotice(`${result.document.name} was accepted for ingestion.`);
      setFile(null);
      setFileVersion((value) => value + 1);
      await client.invalidateQueries({ queryKey: ["kb-documents", key] });
    } catch (cause) {
      setUploadError(message(cause));
    } finally {
      setUploadPending(false);
    }
  }
  function toggle(id: string) {
    setSelected((current) =>
      current.includes(id)
        ? current.filter((value) => value !== id)
        : [...current, id].slice(0, 50),
    );
  }
  async function remove(id: string) {
    if (!key || deletePending) return;
    setDeletePending(true);
    setDeleteError(null);
    try {
      await deleteDocument(key, id);
      setSelected((current) => current.filter((value) => value !== id));
      setDeleting(null);
      await client.invalidateQueries({ queryKey: ["kb-documents", key] });
    } catch (cause) {
      setDeleteError(message(cause));
    } finally {
      setDeletePending(false);
    }
  }
  async function search() {
    if (!key || !query.trim() || searchPending) return;
    const abort = new AbortController();
    searchAbort.current = abort;
    setSearchPending(true);
    setSearchError(null);
    setResults(null);
    try {
      const response = await searchKnowledge(
        key,
        query.trim(),
        selected,
        limit,
        abort.signal,
      );
      setResults(response.chunks);
      setSearchScope(
        selected.length
          ? `${selected.length} selected document${selected.length === 1 ? "" : "s"}`
          : "all ready documents",
      );
    } catch (cause) {
      if (!abort.signal.aborted) setSearchError(message(cause));
    } finally {
      searchAbort.current = null;
      setSearchPending(false);
    }
  }

  if (!key)
    return (
      <div className="kb-gate">
        <span className="kb-kicker">KNOWLEDGE BASE</span>
        <h1>Connect to manage your sources.</h1>
        <p>
          Upload, search, and use tenant-scoped documents with a NeuroRoute API
          key.
        </p>
        <Button asChild>
          <Link to="/app/connect">
            Connect API key <ArrowRight size={16} />
          </Link>
        </Button>
      </div>
    );

  const readySelected = selected.filter((id) =>
    sourceDocuments.some((doc) => doc.doc_id === id && doc.status === "ready"),
  );
  const playgroundHref = readySelected.length
    ? `/app/playground?docs=${encodeURIComponent(readySelected.join(","))}`
    : "/app/playground";
  const activeJob = job.data as KnowledgeJob | undefined;

  return (
    <div className="kb-page">
      <header className="kb-heading">
        <div>
          <span className="kb-kicker">KNOWLEDGE BASE</span>
          <h1>Give answers a source.</h1>
          <p>
            Add documents, follow ingestion, search the indexed chunks, and send
            ready sources into inference.
          </p>
        </div>
        <BookOpen size={37} aria-hidden="true" />
      </header>
      <nav className="kb-quick-nav" aria-label="Knowledge base sections"><a href="#kb-search-title"><Search size={16} /> Search sources</a><a href="#kb-docs-title"><FileText size={16} /> Manage sources</a></nav>
      <div className="kb-top-grid">
        <section className={`kb-panel kb-drop-zone ${dragging ? "is-dragging" : ""}`} aria-labelledby="kb-upload-title" onDragOver={(event) => { event.preventDefault(); if (!uploadPending) setDragging(true); }} onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node)) setDragging(false); }} onDrop={dropFile}>
          <div className="kb-panel-head">
            <div>
              <span className="kb-kicker">SOURCE INGESTION</span>
              <h2 id="kb-upload-title">Upload a document</h2>
            </div>
            <UploadCloud size={20} />
          </div>
          <p>
            Drop a TXT, PDF, or DOCX here, or choose a file. Supported files are checked before indexing.
          </p>
          <label htmlFor="kb-file">Choose file</label>
          <input
            id="kb-file"
            key={fileVersion}
            type="file"
            accept=".txt,.pdf,.docx,text/plain,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            onChange={chooseFile}
            disabled={uploadPending}
          />
          {file && (
            <p className="kb-file-choice">
              <FileText size={16} /> {file.name} · {formatSize(file.size)}
            </p>
          )}
          <Button
            type="button"
            className="kb-upload-action"
            disabled={!file || uploadPending}
            onClick={() => void upload()}
          >
            {uploadPending ? (
              <LoaderCircle className="kb-spin" size={16} />
            ) : (
              <UploadCloud size={16} />
            )}{" "}
            Upload and index
          </Button>
          {uploadError && (
            <p className="kb-error" role="alert">
              {uploadError}
            </p>
          )}
          {uploadNotice && (
            <p className="kb-success" role="status">
              {uploadNotice}
            </p>
          )}
          {jobId && (
            <div className="kb-job">
              <span className="kb-kicker">LATEST INGESTION JOB</span>
              {job.isError ? (
                <p className="kb-error">{message(job.error)}</p>
              ) : activeJob ? (
                <>
                  <div className="kb-job-line">
                    <strong>{activeJob.status}</strong>
                    <span>
                      {activeJob.total_chunks == null
                        ? `${activeJob.progress} chunks processed`
                        : `${activeJob.progress} / ${activeJob.total_chunks} chunks`}
                    </span>
                  </div>
                  {activeJob.total_chunks != null &&
                    activeJob.total_chunks > 0 && (
                      <progress
                        value={activeJob.progress}
                        max={activeJob.total_chunks}
                      />
                    )}
                  {activeJob.reason && <p>{activeJob.reason}</p>}
                </>
              ) : (
                <p>Loading job status…</p>
              )}
            </div>
          )}
        </section>
        <section className="kb-panel" aria-labelledby="kb-search-title">
          <div className="kb-panel-head">
            <div>
              <span className="kb-kicker">HYBRID RETRIEVAL</span>
              <h2 id="kb-search-title">Search indexed sources</h2>
            </div>
            <Search size={20} />
          </div>
          <p>
            {selected.length
              ? `Searching ${selected.length} selected document${selected.length === 1 ? "" : "s"}.`
              : "Searching all ready documents."}{" "}
            Select ready documents below to narrow the scope.
          </p>
          <label htmlFor="kb-query">Search query</label>
          <textarea
            id="kb-query"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            rows={3}
            maxLength={8000}
            placeholder="Search for a term, ID, concept, or passage"
            disabled={searchPending}
          />
          <div className="kb-search-actions">
            <label htmlFor="kb-limit">
              Results{" "}
              <select
                id="kb-limit"
                value={limit}
                onChange={(event) => setLimit(Number(event.target.value))}
                disabled={searchPending}
              >
                {[5, 10, 20].map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </label>
            <Button
              type="button"
              disabled={!query.trim() || searchPending}
              onClick={() => void search()}
            >
              {searchPending ? (
                <LoaderCircle className="kb-spin" size={16} />
              ) : (
                <Search size={16} />
              )}{" "}
              Search
            </Button>
          </div>
          {searchError && (
            <p className="kb-error" role="alert">
              {searchError}
            </p>
          )}
        </section>
      </div>
      <section className="kb-panel" aria-labelledby="kb-docs-title">
        <div className="kb-panel-head">
          <div>
            <span className="kb-kicker">TENANT DOCUMENTS</span>
            <h2 id="kb-docs-title">Your sources</h2>
          </div>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() =>
              void client.invalidateQueries({ queryKey: ["kb-documents", key] })
            }
          >
            Refresh
          </Button>
        </div>
        <p>
          Leave sources unselected to search all ready documents. Select one or more to limit search and inference to those sources.
        </p>
        {documents.isPending && <p className="kb-muted">Loading documents…</p>}
        {documents.isError && (
          <p className="kb-error" role="alert">
            {message(documents.error)}
          </p>
        )}
        {sourceDocuments.length === 0 && !documents.isPending && (
          <p className="kb-empty">
            No documents on this page. Upload a source to begin.
          </p>
        )}
        <div className="kb-doc-list">
          {sourceDocuments.map((doc) => (
            <article className="kb-doc" key={doc.doc_id}>
              <label className="kb-doc-choice">
                <input
                  type="checkbox"
                  checked={selected.includes(doc.doc_id)}
                  onChange={() => toggle(doc.doc_id)}
                  disabled={doc.status !== "ready"}
                  aria-label={`Select ${doc.name}`}
                />
                <span className="kb-doc-icon">
                  <FileText size={19} />
                </span>
                <span className="kb-doc-main">
                  <strong>{doc.name}</strong>
                  <small>
                    {formatSize(doc.source_bytes)} · {date(doc.created_at)} ·{" "}
                    {doc.chunk_count} chunks
                  </small>
                </span>
              </label>
              <div className="kb-doc-side">
                <span className={`kb-status is-${doc.status}`}>
                  {doc.status}
                </span>
                {doc.reason && <small>{doc.reason}</small>}
                {deleting === doc.doc_id ? (
                  <div className="kb-delete-confirm">
                    <span>Remove this document and its indexed chunks?</span>
                    <Button
                      type="button"
                      size="sm"
                      variant="secondary"
                      className="kb-delete-button"
                      disabled={deletePending}
                      onClick={() => void remove(doc.doc_id)}
                    >
                      Remove
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="secondary"
                      disabled={deletePending}
                      onClick={() => setDeleting(null)}
                    >
                      Cancel
                    </Button>
                  </div>
                ) : (
                  <button
                    type="button"
                    className="kb-remove-button"
                    onClick={() => {
                      setDeleting(doc.doc_id);
                      setDeleteError(null);
                    }}
                    aria-label={`Remove ${doc.name}`}
                  >
                    <Trash2 size={17} /> Remove
                  </button>
                )}
              </div>
            </article>
          ))}
        </div>
        {deleteError && (
          <p className="kb-error" role="alert">
            {deleteError}
          </p>
        )}
        {documents.hasNextPage && <div className="kb-load-more"><Button type="button" size="sm" variant="secondary" disabled={documents.isFetchingNextPage} onClick={() => void documents.fetchNextPage()}>{documents.isFetchingNextPage ? "Loading sources…" : "Load more sources"}</Button></div>}
        <div className="kb-infer-link">
          <p>
            {readySelected.length
              ? `${readySelected.length} ready document${readySelected.length === 1 ? "" : "s"} selected for inference.`
              : "Ask across all ready documents, or select sources to narrow the search."}
          </p>
          <Button asChild variant="secondary">
            <Link to={playgroundHref}>
              Ask in Playground <ArrowRight size={16} />
            </Link>
          </Button>
        </div>
      </section>
      <section className="kb-panel" aria-labelledby="kb-results-title">
        <div className="kb-panel-head">
          <div>
            <span className="kb-kicker">RETRIEVED EVIDENCE</span>
            <h2 id="kb-results-title">Search results</h2>
          </div>
        </div>
        {results === null ? (
          <p className="kb-muted">
            Run a search to inspect actual indexed chunks.
          </p>
        ) : results.length === 0 ? (
          <p className="kb-muted">
            No chunks matched that query in {searchScope}.
          </p>
        ) : (
          <>
            <p className="kb-muted">
              {results.length} chunks returned from {searchScope}. Scores use
              reciprocal-rank fusion and are not answer confidence.
            </p>
            <div className="kb-results">
              {results.map((chunk) => (
                <article key={chunk.chunk_id}>
                  <div className="kb-result-meta">
                    <strong>{chunk.source_name ?? sourceDocuments.find((doc) => doc.doc_id === chunk.doc_id)?.name ?? "Uploaded source"}</strong>
                    <span>Chunk {chunk.ordinal + 1}</span>
                    <span>
                      {chunk.retrieval_sources.join(" + ") ||
                        "retrieval source unknown"}
                    </span>
                  </div>
                  <p>{chunk.text}</p>
                  <small>
                    Rank fusion score{" "}
                    {Number.isFinite(chunk.score)
                      ? chunk.score.toFixed(4)
                      : "unknown"}{" "}
                  </small>
                </article>
              ))}
            </div>
          </>
        )}
      </section>
    </div>
  );
}

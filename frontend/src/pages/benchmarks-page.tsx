import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  BarChart3,
  Download,
  LoaderCircle,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { useState, type ChangeEvent } from "react";
import { Link, useSearchParams } from "react-router";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { Button } from "@/components/ui/button";
import { FormattedAnswer } from "@/components/formatted-answer";
import { ApiClientError } from "@/lib/api";
import { csvCell, downloadText } from "@/lib/download";
import {
  changeBenchmarkState,
  createBenchmark,
  getBenchmark,
  listBenchmarks,
  uploadBenchmark,
  validHuggingFaceDataset,
  type BenchmarkItemInput,
  type HuggingFaceSource,
} from "@/lib/benchmarks";
import type { Mode } from "@/lib/inference";
import { useSession } from "@/lib/session";

import "@/benchmarks.css";

const modeOptions: Mode[] = ["eco", "balanced", "accuracy", "realtime"];
type Source = "inline" | "jsonl" | "huggingface";
function message(error: unknown) {
  return error instanceof ApiClientError
    ? error.message
    : error instanceof Error
      ? error.message
      : "The benchmark request failed.";
}
function date(value?: string) {
  if (!value) return "Unknown time";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? "Unknown time"
    : parsed.toLocaleString();
}
function number(value: number | null | undefined, digits = 0) {
  return value == null || !Number.isFinite(value)
    ? "Unknown"
    : value.toLocaleString(undefined, { maximumFractionDigits: digits });
}
function percent(value: number | null | undefined) {
  return value == null || !Number.isFinite(value)
    ? "Unknown"
    : `${(value * 100).toFixed(1)}%`;
}

export function BenchmarksPage() {
  const { key } = useSession();
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const runId = params.get("run") ?? "";
  const [source, setSource] = useState<Source>("inline");
  const [items, setItems] = useState<BenchmarkItemInput[]>([
    { text: "", expected: "", category: "uncategorized" },
  ]);
  const [file, setFile] = useState<File | null>(null);
  const [fileVersion, setFileVersion] = useState(0);
  const [hf, setHf] = useState<HuggingFaceSource>({
    dataset: "",
    config: "",
    split: "",
    text_column: "",
    expected_column: null,
    category_column: null,
    offset: 0,
    count: 20,
  });
  const [modes, setModes] = useState<Mode[]>(["balanced"]);
  const [strategy, setStrategy] = useState<
    "auto" | "ground_truth" | "independent"
  >("auto");
  const [submitPending, setSubmitPending] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [actionPending, setActionPending] = useState(false);
  const [exportPending, setExportPending] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);

  const runs = useQuery({
    queryKey: ["benchmarks", key],
    queryFn: ({ signal }) => listBenchmarks(key!, signal),
    enabled: Boolean(key),
    refetchInterval: (query) =>
      query.state.data?.items.some(
        (run) => run.status === "queued" || run.status === "running",
      )
        ? 5000
        : false,
  });
  const detail = useQuery({
    queryKey: ["benchmark", key, runId, offset],
    queryFn: ({ signal }) => getBenchmark(key!, runId, offset, signal),
    enabled: Boolean(key && runId),
    refetchInterval: (query) =>
      query.state.data &&
      ["queued", "running"].includes(query.state.data.status)
        ? 4000
        : false,
  });

  function select(id: string) {
    setParams(id ? { run: id } : {});
    setOffset(0);
    setActionError(null);
  }
  function updateItem(
    index: number,
    field: keyof BenchmarkItemInput,
    value: string,
  ) {
    setItems((current) =>
      current.map((item, position) =>
        position === index ? { ...item, [field]: value } : item,
      ),
    );
  }
  function toggleMode(mode: Mode) {
    setModes((current) =>
      current.includes(mode)
        ? current.length > 1
          ? current.filter((value) => value !== mode)
          : current
        : [...current, mode],
    );
  }
  function chooseFile(event: ChangeEvent<HTMLInputElement>) {
    setFile(event.target.files?.[0] ?? null);
    setSubmitError(null);
  }
  function validate() {
    if (source === "inline") {
      if (
        !items.length ||
        items.some((item) => !item.text.trim() || !item.category.trim())
      )
        throw new Error("Every item needs a prompt and category.");
      if (
        strategy === "ground_truth" &&
        items.some((item) => !item.expected?.trim())
      )
        throw new Error(
          "Ground-truth scoring needs an expected answer for every item.",
        );
    } else if (source === "jsonl") {
      if (!file) throw new Error("Choose a JSONL file.");
    } else {
      if (!validHuggingFaceDataset(hf.dataset))
        throw new Error("Dataset must be an owner/name identifier.");
      if (!hf.config.trim() || !hf.split.trim() || !hf.text_column.trim())
        throw new Error("Enter a config, split, and text column.");
      if (
        !Number.isInteger(hf.offset) ||
        hf.offset < 0 ||
        !Number.isInteger(hf.count) ||
        hf.count < 1 ||
        hf.count > 500
      )
        throw new Error("Offset and count are outside the supported range.");
      if (strategy === "ground_truth" && !hf.expected_column?.trim())
        throw new Error(
          "Choose an expected-answer column for ground-truth scoring.",
        );
    }
  }
  async function submit() {
    if (!key || submitPending) return;
    try {
      validate();
    } catch (cause) {
      setSubmitError(message(cause));
      return;
    }
    setSubmitPending(true);
    setSubmitError(null);
    try {
      const run =
        source === "jsonl"
          ? await uploadBenchmark(key, file!, modes)
          : await createBenchmark(
              key,
              source === "inline"
                ? {
                    items: items.map((item) => ({
                      text: item.text.trim(),
                      expected: item.expected?.trim() || null,
                      category: item.category.trim(),
                    })),
                    modes,
                    judge_strategy: strategy,
                  }
                : {
                    huggingface: {
                      ...hf,
                      dataset: hf.dataset.trim(),
                      config: hf.config.trim(),
                      split: hf.split.trim(),
                      text_column: hf.text_column.trim(),
                      expected_column: hf.expected_column?.trim() || null,
                      category_column: hf.category_column?.trim() || null,
                    },
                    modes,
                    judge_strategy: strategy,
                  },
            );
      setFile(null);
      setFileVersion((value) => value + 1);
      select(run.run_id);
      await client.invalidateQueries({ queryKey: ["benchmarks", key] });
    } catch (cause) {
      setSubmitError(message(cause));
    } finally {
      setSubmitPending(false);
    }
  }
  async function change(action: "pause" | "resume") {
    if (!key || !runId || actionPending) return;
    setActionPending(true);
    setActionError(null);
    try {
      await changeBenchmarkState(key, runId, action);
      await Promise.all([
        client.invalidateQueries({ queryKey: ["benchmarks", key] }),
        client.invalidateQueries({ queryKey: ["benchmark", key, runId] }),
      ]);
    } catch (cause) {
      setActionError(message(cause));
    } finally {
      setActionPending(false);
    }
  }

  async function exportRun(format: "json" | "csv") {
    if (!key || !runId || exportPending) return;
    setExportPending(true);
    setActionError(null);
    try {
      const first = await getBenchmark(key, runId);
      const items = [...first.items];
      let next = first.next_offset;
      while (next != null) {
        const page = await getBenchmark(key, runId, next);
        items.push(...page.items);
        if (page.next_offset === next) throw new Error("Benchmark pagination did not advance.");
        next = page.next_offset;
      }
      if (format === "json") {
        downloadText(`neuroroute-benchmark-${runId}.json`, JSON.stringify({ ...first, items, next_offset: null }, null, 2), "application/json");
      } else {
        const rows = [["item_id", "ordinal", "mode", "category", "status", "scoring", "adaptive_trace_id", "adaptive_provider", "adaptive_model", "adaptive_quality", "adaptive_latency_ms", "adaptive_cost_usd_eq", "baseline_provider", "baseline_model", "baseline_quality", "baseline_latency_ms", "baseline_cost_usd_eq", "quality_delta"], ...items.map((item) => [item.item_id, item.ordinal, item.mode, item.category, item.status, item.result?.scoring, item.result?.adaptive_trace_id, item.result?.adaptive?.provider, item.result?.adaptive?.model_id, item.result?.adaptive?.quality, item.result?.adaptive?.latency_ms, item.result?.adaptive?.cost_usd_eq, item.result?.baseline?.provider, item.result?.baseline?.model_id, item.result?.baseline?.quality, item.result?.baseline?.latency_ms, item.result?.baseline?.cost_usd_eq, item.result?.quality_delta])];
        downloadText(`neuroroute-benchmark-${runId}.csv`, rows.map((row) => row.map(csvCell).join(",")).join("\r\n"), "text/csv;charset=utf-8");
      }
    } catch (cause) {
      setActionError(message(cause));
    } finally {
      setExportPending(false);
    }
  }

  if (!key)
    return (
      <div className="bench-gate">
        <span className="bench-kicker">BENCHMARK LAB</span>
        <h1>Connect to measure a run.</h1>
        <p>
          Benchmarks are tenant scoped and execute against your configured
          providers.
        </p>
        <Button asChild>
          <Link to="/app/connect">
            Connect API key <ArrowRight size={16} />
          </Link>
        </Button>
      </div>
    );

  const run = detail.data;
  const categories = Object.entries(run?.summary.categories ?? {}).map(
    ([name, item]) => ({
      name,
      adaptive:
        item.adaptive_mean_quality == null
          ? null
          : item.adaptive_mean_quality * 100,
      baseline:
        item.baseline_mean_quality == null
          ? null
          : item.baseline_mean_quality * 100,
      judged: item.judged,
    }),
  );
  const estimatedItems =
    source === "inline"
      ? items.length
      : source === "huggingface"
        ? hf.count
        : null;
  return (
    <div className="bench-page">
      <header className="bench-heading">
        <div>
          <span className="bench-kicker">BENCHMARK LAB</span>
          <h1>Measure the route.</h1>
          <p>
            Submit a real dataset, watch the durable run, and compare adaptive
            inference with Fixed Pipeline.
          </p>
        </div>
        <BarChart3 size={35} aria-hidden="true" />
      </header>
      <div className="bench-layout">
        <div className="bench-left">
          <section className="bench-panel" aria-labelledby="bench-create-title">
            <div className="bench-panel-head">
              <div>
                <span className="bench-kicker">NEW RUN</span>
                <h2 id="bench-create-title">Dataset source</h2>
              </div>
            </div>
            <div
              className="bench-source-tabs"
              role="group"
              aria-label="Benchmark source"
            >
              {(
                [
                  ["inline", "Inline items"],
                  ["jsonl", "JSONL file"],
                  ["huggingface", "Hugging Face"],
                ] as const
              ).map(([value, label]) => (
                <button
                  key={value}
                  type="button"
                  aria-pressed={source === value}
                  className={source === value ? "is-active" : ""}
                  disabled={submitPending}
                  onClick={() => {
                    setSource(value);
                    setSubmitError(null);
                  }}
                >
                  {label}
                </button>
              ))}
            </div>
            {source === "inline" && (
              <div className="bench-inline-items">
                {items.map((item, index) => (
                  <div className="bench-inline-item" key={index}>
                    <div className="bench-inline-head">
                      <strong>Item {index + 1}</strong>
                      <button
                        type="button"
                        disabled={items.length === 1 || submitPending}
                        onClick={() =>
                          setItems((current) =>
                            current.filter((_, position) => position !== index),
                          )
                        }
                        aria-label={`Remove item ${index + 1}`}
                      >
                        <Trash2 size={15} />
                      </button>
                    </div>
                    <label htmlFor={`bench-text-${index}`}>Prompt</label>
                    <textarea
                      id={`bench-text-${index}`}
                      rows={3}
                      value={item.text}
                      onChange={(event) =>
                        updateItem(index, "text", event.target.value)
                      }
                      disabled={submitPending}
                    />
                    <div className="bench-field-row">
                      <div>
                        <label htmlFor={`bench-expected-${index}`}>
                          Expected answer (optional)
                        </label>
                        <input
                          id={`bench-expected-${index}`}
                          value={item.expected ?? ""}
                          onChange={(event) =>
                            updateItem(index, "expected", event.target.value)
                          }
                          disabled={submitPending}
                        />
                      </div>
                      <div>
                        <label htmlFor={`bench-category-${index}`}>
                          Category
                        </label>
                        <input
                          id={`bench-category-${index}`}
                          value={item.category}
                          maxLength={100}
                          onChange={(event) =>
                            updateItem(index, "category", event.target.value)
                          }
                          disabled={submitPending}
                        />
                      </div>
                    </div>
                  </div>
                ))}
                <Button
                  variant="secondary"
                  type="button"
                  disabled={submitPending}
                  onClick={() =>
                    setItems((current) => [
                      ...current,
                      { text: "", expected: "", category: "uncategorized" },
                    ])
                  }
                >
                  <Plus size={16} /> Add item
                </Button>
              </div>
            )}
            {source === "jsonl" && (
              <div className="bench-source-form">
                <p>
                  One JSON object per line with <code>text</code>, optional{" "}
                  <code>expected</code>, and optional <code>category</code>. The
                  file can be up to one megabyte. JSONL uses automatic scoring.
                </p>
                <label htmlFor="bench-file">JSONL file</label>
                <input
                  id="bench-file"
                  key={fileVersion}
                  type="file"
                  accept=".jsonl,.ndjson,application/x-ndjson,application/jsonl,text/plain"
                  onChange={chooseFile}
                  disabled={submitPending}
                />
                {file && (
                  <p>
                    {file.name} · {(file.size / 1024).toFixed(1)} KB
                  </p>
                )}
              </div>
            )}
            {source === "huggingface" && (
              <div className="bench-source-form">
                <p>
                  Import a bounded slice from the Hugging Face dataset viewer.
                  Enter the exact dataset and column names.
                </p>
                <div className="bench-field-row">
                  <div>
                    <label htmlFor="bench-dataset">Dataset owner/name</label>
                    <input
                      id="bench-dataset"
                      value={hf.dataset}
                      onChange={(event) =>
                        setHf({ ...hf, dataset: event.target.value })
                      }
                      disabled={submitPending}
                    />
                  </div>
                  <div>
                    <label htmlFor="bench-config">Config</label>
                    <input
                      id="bench-config"
                      value={hf.config}
                      onChange={(event) =>
                        setHf({ ...hf, config: event.target.value })
                      }
                      disabled={submitPending}
                    />
                  </div>
                </div>
                <div className="bench-field-row">
                  <div>
                    <label htmlFor="bench-split">Split</label>
                    <input
                      id="bench-split"
                      value={hf.split}
                      onChange={(event) =>
                        setHf({ ...hf, split: event.target.value })
                      }
                      disabled={submitPending}
                    />
                  </div>
                  <div>
                    <label htmlFor="bench-text-column">Text column</label>
                    <input
                      id="bench-text-column"
                      value={hf.text_column}
                      onChange={(event) =>
                        setHf({ ...hf, text_column: event.target.value })
                      }
                      disabled={submitPending}
                    />
                  </div>
                </div>
                <div className="bench-field-row">
                  <div>
                    <label htmlFor="bench-expected-column">
                      Expected answer column (optional)
                    </label>
                    <input
                      id="bench-expected-column"
                      value={hf.expected_column ?? ""}
                      onChange={(event) =>
                        setHf({ ...hf, expected_column: event.target.value })
                      }
                      disabled={submitPending}
                    />
                  </div>
                  <div>
                    <label htmlFor="bench-category-column">
                      Category column (optional)
                    </label>
                    <input
                      id="bench-category-column"
                      value={hf.category_column ?? ""}
                      onChange={(event) =>
                        setHf({ ...hf, category_column: event.target.value })
                      }
                      disabled={submitPending}
                    />
                  </div>
                </div>
                <div className="bench-field-row">
                  <div>
                    <label htmlFor="bench-offset">Offset</label>
                    <input
                      id="bench-offset"
                      type="number"
                      min="0"
                      step="1"
                      value={hf.offset}
                      onChange={(event) =>
                        setHf({ ...hf, offset: Number(event.target.value) })
                      }
                      disabled={submitPending}
                    />
                  </div>
                  <div>
                    <label htmlFor="bench-count">Count</label>
                    <input
                      id="bench-count"
                      type="number"
                      min="1"
                      max="500"
                      step="1"
                      value={hf.count}
                      onChange={(event) =>
                        setHf({ ...hf, count: Number(event.target.value) })
                      }
                      disabled={submitPending}
                    />
                  </div>
                </div>
              </div>
            )}
            <div className="bench-config">
              <span className="bench-kicker">ROUTING MODES</span>
              <div className="bench-mode-list">
                {modeOptions.map((mode) => (
                  <label key={mode}>
                    <input
                      type="checkbox"
                      checked={modes.includes(mode)}
                      onChange={() => toggleMode(mode)}
                      disabled={submitPending}
                    />{" "}
                    {mode}
                  </label>
                ))}
              </div>
              {source !== "jsonl" && (
                <>
                  <label htmlFor="bench-strategy">Scoring strategy</label>
                  <select
                    id="bench-strategy"
                    value={strategy}
                    onChange={(event) =>
                      setStrategy(event.target.value as typeof strategy)
                    }
                    disabled={submitPending}
                  >
                    <option value="auto">
                      Auto: ground truth if provided, otherwise independent
                      judge
                    </option>
                    <option value="ground_truth">
                      Ground truth (requires every expected answer)
                    </option>
                    <option value="independent">Independent judge</option>
                  </select>
                </>
              )}
              {estimatedItems != null && (
                <p>
                  {estimatedItems} item{estimatedItems === 1 ? "" : "s"} ×{" "}
                  {modes.length} mode{modes.length === 1 ? "" : "s"} ={" "}
                  {estimatedItems * modes.length} planned evaluations.
                </p>
              )}
              <p className="bench-muted">
                Runs can consume provider quota. Results may remain unjudged if
                a baseline or independent judge is unavailable.
              </p>
              <Button
                type="button"
                disabled={submitPending || (source === "jsonl" && !file)}
                onClick={() => void submit()}
              >
                {submitPending ? (
                  <LoaderCircle className="bench-spin" size={16} />
                ) : (
                  <UploadCloud size={16} />
                )}{" "}
                Submit benchmark
              </Button>
              {submitError && (
                <p className="bench-error" role="alert">
                  {submitError}
                </p>
              )}
            </div>
          </section>
          <section
            className="bench-panel"
            aria-labelledby="bench-history-title"
          >
            <div className="bench-panel-head">
              <div>
                <span className="bench-kicker">DURABLE RUNS</span>
                <h2 id="bench-history-title">History</h2>
              </div>
              <button
                className="bench-icon-button"
                type="button"
                aria-label="Refresh benchmarks"
                onClick={() =>
                  void client.invalidateQueries({
                    queryKey: ["benchmarks", key],
                  })
                }
              >
                <RefreshCw size={17} />
              </button>
            </div>
            {runs.isPending && <p className="bench-muted">Loading runs…</p>}
            {runs.isError && (
              <p className="bench-error" role="alert">
                {message(runs.error)}
              </p>
            )}
            {runs.data?.items.length === 0 && (
              <p className="bench-muted">No benchmark runs yet.</p>
            )}
            <div className="bench-runs">
              {runs.data?.items.map((item) => (
                <button
                  type="button"
                  key={item.run_id}
                  className={item.run_id === runId ? "is-active" : ""}
                  onClick={() => select(item.run_id)}
                >
                  <span>
                    <strong>{String(item.source.type ?? "benchmark")}</strong>
                    <small className={`bench-status is-${item.status}`}>
                      {item.status}
                    </small>
                  </span>
                  <small>{date(item.created_at)}</small>
                  <span>
                    {item.progress} / {item.total} evaluations ·{" "}
                    {item.modes.join(", ")}
                  </span>
                </button>
              ))}
            </div>
          </section>
        </div>
      </div>
      <div className="bench-right">
        {!runId && (
          <section className="bench-panel bench-empty">
            <BarChart3 size={37} />
            <h2>Select a run</h2>
            <p>
              Submitted benchmarks appear here with progress, judged quality,
              category results, and per-item outcomes.
            </p>
          </section>
        )}
        {runId && detail.isPending && (
          <section className="bench-panel">
            <p className="bench-muted">Loading benchmark…</p>
          </section>
        )}
        {runId && detail.isError && (
          <section className="bench-panel">
            <p className="bench-error" role="alert">
              {message(detail.error)}
            </p>
          </section>
        )}
        {run && (
          <>
            <section
              className="bench-panel"
              aria-labelledby="bench-result-title"
            >
              <div className="bench-panel-head">
                <div>
                  <span className="bench-kicker">RUN DETAIL</span>
                  <h2 id="bench-result-title">
                    {String(run.source.type ?? "Benchmark")} benchmark
                  </h2>
                </div>
                <span className={`bench-status is-${run.status}`}>
                  {run.status}
                </span>
              </div>
              <p className="bench-muted">
                {date(run.created_at)}
              </p>
              <div className="bench-progress-row">
                <strong>
                  {run.progress} / {run.total} evaluations
                </strong>
                <span>{run.judge_strategy} scoring</span>
              </div>
              <progress value={run.progress} max={run.total || 1} />
              <div className="bench-run-actions">
                <Button variant="secondary" type="button" disabled={exportPending} onClick={() => void exportRun("json")}><Download size={16} /> Export JSON</Button>
                <Button variant="secondary" type="button" disabled={exportPending} onClick={() => void exportRun("csv")}><Download size={16} /> Export CSV</Button>
                {["queued", "running"].includes(run.status) && (
                  <Button
                    variant="secondary"
                    type="button"
                    disabled={actionPending}
                    onClick={() => void change("pause")}
                  >
                    <Pause size={16} /> Pause
                  </Button>
                )}
                {run.status === "paused" && (
                  <Button
                    variant="secondary"
                    type="button"
                    disabled={actionPending}
                    onClick={() => void change("resume")}
                  >
                    <Play size={16} /> Resume
                  </Button>
                )}
                <Button
                  variant="secondary"
                  type="button"
                  onClick={() =>
                    void client.invalidateQueries({
                      queryKey: ["benchmark", key, runId],
                    })
                  }
                >
                  <RefreshCw size={16} /> Refresh
                </Button>
              </div>
              {actionError && (
                <p className="bench-error" role="alert">
                  {actionError}
                </p>
              )}
              <div className="bench-stats">
                <div>
                  <span>Judged</span>
                  <strong>{run.summary.judged}</strong>
                </div>
                <div>
                  <span>Unjudged / pending</span>
                  <strong>{run.summary.unjudged}</strong>
                </div>
                <div>
                  <span>Adaptive mean quality</span>
                  <strong>{percent(run.summary.adaptive_mean_quality)}</strong>
                </div>
                <div>
                  <span>Baseline mean quality</span>
                  <strong>{percent(run.summary.baseline_mean_quality)}</strong>
                </div>
              </div>
              <p className="bench-muted">
                Quality retained:{" "}
                {run.summary.quality_retained_pct == null
                  ? "Unknown"
                  : `${number(run.summary.quality_retained_pct, 1)}%`}
                . Ground truth uses exact or numeric matching; independent
                scoring uses a cross-family judge when available.
              </p>
            </section>
            <section
              className="bench-panel"
              aria-labelledby="bench-category-title"
            >
              <div className="bench-panel-head">
                <div>
                  <span className="bench-kicker">CATEGORY BREAKDOWN</span>
                  <h2 id="bench-category-title">Observed quality</h2>
                </div>
              </div>
              {categories.some((item) => item.judged > 0) ? (
                <div
                  className="bench-chart"
                  role="img"
                  aria-label="Adaptive and baseline mean quality by category"
                >
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={categories.filter((item) => item.judged > 0)}
                      margin={{ top: 10, right: 10, left: 0, bottom: 5 }}
                    >
                      <CartesianGrid
                        stroke="#4f3961"
                        strokeDasharray="3 5"
                        vertical={false}
                      />
                      <XAxis
                        dataKey="name"
                        tick={{ fill: "#c4b2d3", fontSize: 11 }}
                      />
                      <YAxis
                        domain={[0, 100]}
                        unit="%"
                        tick={{ fill: "#c4b2d3", fontSize: 11 }}
                      />
                      <Tooltip
                        contentStyle={{
                          background: "#1c102e",
                          border: "1px solid #8665a7",
                          borderRadius: 10,
                          color: "#fff",
                        }}
                      />
                      <Legend />
                      <Bar
                        dataKey="adaptive"
                        name="Adaptive"
                        fill="#ab7bf2"
                        radius={[5, 5, 0, 0]}
                      />
                      <Bar
                        dataKey="baseline"
                        name="Baseline"
                        fill="#61dccc"
                        radius={[5, 5, 0, 0]}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <p className="bench-muted">No judged category pairs yet.</p>
              )}
              <div className="bench-category-list">
                {Object.entries(run.summary.categories).map(([name, item]) => (
                  <div key={name}>
                    <strong>{name}</strong>
                    <span>
                      {item.judged} judged / {item.total} total
                    </span>
                    <span>
                      Adaptive {percent(item.adaptive_mean_quality)} · Baseline{" "}
                      {percent(item.baseline_mean_quality)}
                    </span>
                  </div>
                ))}
              </div>
            </section>
            <section
              className="bench-panel"
              aria-labelledby="bench-pairs-title"
            >
              <div className="bench-panel-head">
                <div>
                  <span className="bench-kicker">PAIRED MEASUREMENTS</span>
                  <h2 id="bench-pairs-title">Savings and difference</h2>
                </div>
              </div>
              <div className="bench-pairs">
                {(
                  [
                    ["Quality difference", "quality_delta", "", 3],
                    ["Reference cost saved", "cost_saved_usd_eq", " USD", 6],
                    ["Latency saved", "latency_saved_ms", " ms", 1],
                    ["Tokens saved", "tokens_saved", "", 1],
                  ] as const
                ).map(([label, id, unit, digits]) => {
                  const value = run.summary.paired_metrics[id];
                  return (
                    <div key={id}>
                      <span>{label}</span>
                      <strong>
                        {value?.mean == null
                          ? "Insufficient paired data"
                          : `${number(value.mean, digits)}${unit}`}
                      </strong>
                      <small>
                        {value?.samples ?? 0} pairs
                        {value?.ci95
                          ? ` · 95% interval ${number(value.ci95[0], digits)} to ${number(value.ci95[1], digits)}${unit}`
                          : ""}
                      </small>
                    </div>
                  );
                })}
              </div>
              <p className="bench-muted">
                {run.summary.cost_label}. Latency basis:{" "}
                {run.summary.latency_basis.replaceAll("_", " ")}.
              </p>
            </section>
            <section
              className="bench-panel"
              aria-labelledby="bench-items-title"
            >
              <div className="bench-panel-head">
                <div>
                  <span className="bench-kicker">ITEM OUTCOMES</span>
                  <h2 id="bench-items-title">Evaluations</h2>
                </div>
              </div>
              <div className="bench-item-results">
                {run.items.map((item) => (
                  <article key={item.item_id}>
                    <div className="bench-item-head">
                      <strong>
                        Item {item.ordinal + 1} · {item.mode}
                      </strong>
                      <span
                        className={`bench-status is-${item.result?.status ?? item.status}`}
                      >
                        {item.result?.status ?? item.status}
                      </span>
                    </div>
                    <p className="bench-muted">
                      Category: {item.category} · Scoring:{" "}
                      {item.result?.scoring ?? "Unavailable"}
                    </p>
                    {item.result?.reason && (
                      <p className="bench-muted">
                        Reason: {item.result.reason}
                      </p>
                    )}
                    {item.result?.status === "judged" && (
                      <div className="bench-outcome-grid">
                        <div>
                          <span>Adaptive</span>
                          <strong>
                            {item.result.adaptive?.provider} /{" "}
                            {item.result.adaptive?.model_id}
                          </strong>
                          <p>
                            Quality {percent(item.result.adaptive?.quality)} ·
                            Latency {number(item.result.adaptive?.latency_ms)}{" "}
                            ms · Equivalent cost{" "}
                            {number(item.result.adaptive?.cost_usd_eq, 6)} USD
                          </p>
                          {item.result.adaptive?.answer && (
                            <details>
                              <summary>Answer</summary>
                              <FormattedAnswer text={item.result.adaptive.answer} />
                            </details>
                          )}
                        </div>
                        <div>
                          <span>Fixed Pipeline</span>
                          <strong>Configured direct call</strong>
                          <p>
                            Quality {percent(item.result.baseline?.quality)} ·
                            Latency {number(item.result.baseline?.latency_ms)}{" "}
                            ms · Equivalent cost{" "}
                            {number(item.result.baseline?.cost_usd_eq, 6)} USD
                          </p>
                          {item.result.baseline?.answer && (
                            <details>
                              <summary>Answer</summary>
                              <FormattedAnswer text={item.result.baseline.answer} />
                            </details>
                          )}
                        </div>
                      </div>
                    )}
                    {item.result?.adaptive_trace_id && (
                      <Link
                        className="bench-trace-link"
                        to={`/app/traces?trace=${encodeURIComponent(item.result.adaptive_trace_id)}`}
                      >
                        Inspect adaptive trace <ArrowRight size={14} />
                      </Link>
                    )}
                  </article>
                ))}
              </div>
              {run.items.length === 0 && (
                <p className="bench-muted">
                  No item outcomes on this page yet.
                </p>
              )}
              <div className="bench-pagination">
                <Button
                  variant="secondary"
                  size="sm"
                  type="button"
                  disabled={offset === 0 || detail.isFetching}
                  onClick={() => setOffset(Math.max(0, offset - 50))}
                >
                  Previous
                </Button>
                <span>
                  {offset + 1}–{offset + run.items.length}
                </span>
                <Button
                  variant="secondary"
                  size="sm"
                  type="button"
                  disabled={run.next_offset == null || detail.isFetching}
                  onClick={() => setOffset(run.next_offset!)}
                >
                  Next
                </Button>
              </div>
            </section>
          </>
        )}
      </div>
    </div>
  );
}

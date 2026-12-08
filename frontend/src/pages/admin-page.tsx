import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  Check,
  Copy,
  KeyRound,
  LoaderCircle,
  RefreshCw,
  Shield,
  Wrench,
} from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import { Button } from "@/components/ui/button";
import { ConnectPage } from "@/pages/connect-page";
import { ResultDetails } from "@/components/result-details";
import { ApiClientError } from "@/lib/api";
import {
  clearCache,
  createApiKey,
  getAdminRuntime,
  getApiKeyUsage,
  getChaos,
  getKnowledgeSettings,
  getProviderSettings,
  getRuntimeSettings,
  getStorage,
  getTelemetry,
  retrainCalibration,
  revokeApiKey,
  setChaos,
  updateKnowledgeSettings,
  updateProviderSettings,
  updateRuntimeSettings,
  type KeyCreated,
  type VersionedSettings,
} from "@/lib/admin";
import { getKnowledgeJob } from "@/lib/knowledge";
import {
  getCatalogModels,
  getProviderHealth,
  patchModel,
  refreshModels,
  resetProvider,
  type CatalogModel,
  type ModelPatch,
} from "@/lib/providers";
import { useSession } from "@/lib/session";

import "@/admin.css";

const modelCapabilities = [
  "text",
  "vision",
  "audio_stt",
  "embed",
  "json_mode",
  "tools",
  "logprobs",
];
function message(error: unknown) {
  return error instanceof ApiClientError
    ? error.message
    : error instanceof Error
      ? error.message
      : "Action failed.";
}
function display(value: number | null | undefined, digits = 0) {
  return value == null || !Number.isFinite(value)
    ? "Unknown"
    : value.toLocaleString(undefined, { maximumFractionDigits: digits });
}

function SettingsEditor({
  title,
  settings,
  onSave,
}: {
  title: string;
  settings: VersionedSettings | undefined;
  onSave: (version: number, value: Record<string, unknown>) => Promise<unknown>;
}) {
  const [text, setText] = useState(() =>
    JSON.stringify(settings?.value ?? {}, null, 2),
  );
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  async function save() {
    if (!settings?.version || pending) return;
    let value: Record<string, unknown>;
    try {
      const parsed: unknown = JSON.parse(text);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed))
        throw new Error("Settings must be a JSON object.");
      value = parsed as Record<string, unknown>;
    } catch (cause) {
      setError(message(cause));
      return;
    }
    setPending(true);
    setError(null);
    setSaved(false);
    try {
      await onSave(settings.version, value);
      setSaved(true);
    } catch (cause) {
      setError(message(cause));
    } finally {
      setPending(false);
    }
  }
  return (
    <div className="admin-settings-editor">
      <div className="admin-row">
        <strong>{title}</strong>
        <span>Version {settings?.version ?? "unknown"}</span>
      </div>
      {settings?.version ? (
        <>
          <p>
            Edit the complete versioned JSON document. The backend validates all
            fields and rejects stale versions.
          </p>
          <textarea
            aria-label={`${title} JSON`}
            spellCheck={false}
            value={text}
            onChange={(event) => {
              setText(event.target.value);
              setSaved(false);
            }}
            rows={13}
          />
          <Button
            variant="secondary"
            type="button"
            disabled={pending}
            onClick={() => void save()}
          >
            {pending ? (
              <LoaderCircle className="admin-spin" size={15} />
            ) : (
              <Check size={15} />
            )}{" "}
            Save {title.toLowerCase()}
          </Button>
          {saved && <p className="admin-success">Settings saved.</p>}
          {error && (
            <p className="admin-error" role="alert">
              {error}
            </p>
          )}
        </>
      ) : (
        <p className="admin-muted">Versioned settings are unavailable.</p>
      )}
    </div>
  );
}

function ModelEditor({
  model,
  keyValue,
  onSaved,
}: {
  model: CatalogModel;
  keyValue: string;
  onSaved: () => Promise<void>;
}) {
  const [enabled, setEnabled] = useState(model.enabled);
  const [tier, setTier] = useState(model.tier ?? "");
  const [family, setFamily] = useState(model.family ?? "");
  const [capabilities, setCapabilities] = useState(model.capabilities);
  const [priceIn, setPriceIn] = useState(
    model.price_in_per_mtok?.toString() ?? "",
  );
  const [priceOut, setPriceOut] = useState(
    model.price_out_per_mtok?.toString() ?? "",
  );
  const [priceSource, setPriceSource] = useState(model.price_source ?? "");
  const [rpm, setRpm] = useState(model.limits?.rpm?.toString() ?? "");
  const [tpm, setTpm] = useState(model.limits?.tpm?.toString() ?? "");
  const [rpd, setRpd] = useState(model.limits?.rpd?.toString() ?? "");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  function rate(value: string, label: string) {
    if (!value.trim()) return null;
    const parsed = Number(value);
    if (!Number.isInteger(parsed) || parsed <= 0)
      throw new Error(`${label} must be a positive whole number.`);
    return parsed;
  }
  async function save() {
    const patch: ModelPatch = {};
    try {
      if (enabled !== model.enabled) patch.enabled = enabled;
      if (tier !== (model.tier ?? ""))
        patch.tier = tier ? (tier as "small" | "medium" | "large") : null;
      if (family.trim() !== (model.family ?? ""))
        patch.family = family.trim() || null;
      if (
        [...capabilities].sort().join() !==
        [...model.capabilities].sort().join()
      )
        patch.capabilities = capabilities;
      const pricingChanged =
        priceIn.trim() !== (model.price_in_per_mtok?.toString() ?? "") ||
        priceOut.trim() !== (model.price_out_per_mtok?.toString() ?? "");
      if (pricingChanged) {
        if (!priceSource.trim())
          throw new Error(
            "A reference price source is required when prices change.",
          );
        if (
          priceIn.trim() &&
          (!Number.isFinite(Number(priceIn)) || Number(priceIn) < 0)
        )
          throw new Error("Input price must be nonnegative.");
        if (
          priceOut.trim() &&
          (!Number.isFinite(Number(priceOut)) || Number(priceOut) < 0)
        )
          throw new Error("Output price must be nonnegative.");
        if (priceIn.trim() !== (model.price_in_per_mtok?.toString() ?? ""))
          patch.price_in_per_mtok = priceIn.trim() ? Number(priceIn) : null;
        if (priceOut.trim() !== (model.price_out_per_mtok?.toString() ?? ""))
          patch.price_out_per_mtok = priceOut.trim() ? Number(priceOut) : null;
        patch.price_source = priceSource.trim();
      }
      const limits = {
        rpm: rate(rpm, "RPM"),
        tpm: rate(tpm, "TPM"),
        rpd: rate(rpd, "RPD"),
      };
      if (
        JSON.stringify(limits) !==
        JSON.stringify({
          rpm: model.limits?.rpm ?? null,
          tpm: model.limits?.tpm ?? null,
          rpd: model.limits?.rpd ?? null,
        })
      )
        patch.limits = limits;
      if (!Object.keys(patch).length) {
        setError("No model fields have changed.");
        return;
      }
    } catch (cause) {
      setError(message(cause));
      return;
    }
    setPending(true);
    setError(null);
    setSaved(false);
    try {
      await patchModel(keyValue, model.id, patch);
      await onSaved();
      setSaved(true);
    } catch (cause) {
      setError(message(cause));
    } finally {
      setPending(false);
    }
  }
  return (
    <div className="admin-model-editor">
      <div className="admin-row">
        <div>
          <strong>
            {model.provider} / {model.model_id}
          </strong>
          <small>{model.id}</small>
        </div>
        <span>{model.available ? "Discovered" : "Unavailable"}</span>
      </div>
      <div className="admin-field-row">
        <label>
          <input
            type="checkbox"
            checked={enabled}
            onChange={(event) => setEnabled(event.target.checked)}
          />{" "}
          Enabled
        </label>
        <label>
          Tier{" "}
          <select
            value={tier}
            onChange={(event) => setTier(event.target.value)}
          >
            <option value="">Unspecified</option>
            <option value="small">Small</option>
            <option value="medium">Medium</option>
            <option value="large">Large</option>
          </select>
        </label>
        <label>
          Family{" "}
          <input
            value={family}
            onChange={(event) => setFamily(event.target.value)}
            maxLength={100}
          />
        </label>
      </div>
      <fieldset className="admin-capabilities">
        <legend>Capabilities</legend>
        {modelCapabilities.map((name) => (
          <label key={name}>
            <input
              type="checkbox"
              checked={capabilities.includes(name)}
              onChange={() =>
                setCapabilities((current) =>
                  current.includes(name)
                    ? current.filter((item) => item !== name)
                    : [...current, name],
                )
              }
            />{" "}
            {name}
          </label>
        ))}
      </fieldset>
      <div className="admin-field-row">
        <label>
          Input USD / million tokens
          <input
            type="number"
            min="0"
            step="any"
            value={priceIn}
            onChange={(event) => setPriceIn(event.target.value)}
          />
        </label>
        <label>
          Output USD / million tokens
          <input
            type="number"
            min="0"
            step="any"
            value={priceOut}
            onChange={(event) => setPriceOut(event.target.value)}
          />
        </label>
        <label>
          Price source
          <input
            value={priceSource}
            onChange={(event) => setPriceSource(event.target.value)}
            maxLength={300}
          />
        </label>
      </div>
      <div className="admin-field-row">
        <label>
          Requests / minute
          <input
            type="number"
            min="1"
            step="1"
            value={rpm}
            onChange={(event) => setRpm(event.target.value)}
          />
        </label>
        <label>
          Tokens / minute
          <input
            type="number"
            min="1"
            step="1"
            value={tpm}
            onChange={(event) => setTpm(event.target.value)}
          />
        </label>
        <label>
          Requests / day
          <input
            type="number"
            min="1"
            step="1"
            value={rpd}
            onChange={(event) => setRpd(event.target.value)}
          />
        </label>
      </div>
      <Button type="button" disabled={pending} onClick={() => void save()}>
        {pending ? (
          <LoaderCircle className="admin-spin" size={15} />
        ) : (
          <Check size={15} />
        )}{" "}
        Save model overrides
      </Button>
      {saved && <p className="admin-success">Model overrides saved.</p>}
      {error && (
        <p className="admin-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

export function AdminPage() {
  const { adminKey: key } = useSession();
  const client = useQueryClient();
  const [params] = useSearchParams();
  const [modelId, setModelId] = useState(params.get("model") ?? "");
  const [providerName, setProviderName] = useState("");
  const [action, setAction] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);
  const [keyName, setKeyName] = useState("");
  const [keyRole, setKeyRole] = useState<"admin" | "user">("user");
  const [created, setCreated] = useState<KeyCreated | null>(null);
  const [keyId, setKeyId] = useState("");
  const [usageDays, setUsageDays] = useState(30);
  const [usageLookup, setUsageLookup] = useState<string | null>(null);
  const [revokeConfirm, setRevokeConfirm] = useState(false);
  const [chaosMode, setChaosMode] = useState<"open" | "latency" | "off">("off");
  const [chaosDuration, setChaosDuration] = useState(5);
  const [chaosLatency, setChaosLatency] = useState(1000);
  const [cacheScope, setCacheScope] = useState<
    "semantic" | "query_memory" | "tool" | "all"
  >("semantic");
  const [cacheConfirm, setCacheConfirm] = useState(false);
  const [calibrationJobId, setCalibrationJobId] = useState<string | null>(null);

  const runtime = useQuery({
    queryKey: ["admin-runtime", key],
    queryFn: ({ signal }) => getAdminRuntime(key!, signal),
    enabled: Boolean(key),
    retry: false,
    refetchInterval: 15000,
  });
  const allowed = Boolean(key && runtime.isSuccess);
  const models = useQuery({
    queryKey: ["catalog-models", key],
    queryFn: ({ signal }) => getCatalogModels(key!, signal),
    enabled: allowed,
  });
  const providers = useQuery({
    queryKey: ["provider-health", key],
    queryFn: ({ signal }) => getProviderHealth(key!, signal),
    enabled: allowed,
  });
  const runtimeSettings = useQuery({
    queryKey: ["admin-settings", key, "runtime"],
    queryFn: ({ signal }) => getRuntimeSettings(key!, signal),
    enabled: allowed,
  });
  const providerSettings = useQuery({
    queryKey: ["admin-settings", key, "providers"],
    queryFn: ({ signal }) => getProviderSettings(key!, signal),
    enabled: allowed,
  });
  const knowledgeSettings = useQuery({
    queryKey: ["admin-settings", key, "knowledge"],
    queryFn: ({ signal }) => getKnowledgeSettings(key!, signal),
    enabled: allowed,
  });
  const storage = useQuery({
    queryKey: ["admin-storage", key],
    queryFn: ({ signal }) => getStorage(key!, signal),
    enabled: allowed,
  });
  const telemetry = useQuery({
    queryKey: ["admin-telemetry", key],
    queryFn: ({ signal }) => getTelemetry(key!, signal),
    enabled: allowed,
  });
  const chaos = useQuery({
    queryKey: ["admin-chaos", key],
    queryFn: ({ signal }) => getChaos(key!, signal),
    enabled: allowed,
  });
  const usage = useQuery({
    queryKey: ["admin-key-usage", key, usageLookup, usageDays],
    queryFn: () => getApiKeyUsage(key!, usageLookup!, usageDays),
    enabled: allowed && Boolean(usageLookup),
  });
  const calibrationJob = useQuery({
    queryKey: ["admin-calibration-job", key, calibrationJobId],
    queryFn: ({ signal }) => getKnowledgeJob(key!, calibrationJobId!, signal),
    enabled: allowed && Boolean(calibrationJobId),
    refetchInterval: (query) =>
      query.state.data &&
      ["done", "failed", "cancelled"].includes(query.state.data.status)
        ? false
        : 5000,
  });

  async function execute(
    label: string,
    task: () => Promise<unknown>,
    after?: () => Promise<unknown>,
  ) {
    if (action) return;
    setAction(label);
    setActionError(null);
    setActionNotice(null);
    try {
      await task();
      if (after) await after();
      setActionNotice(`${label} completed.`);
    } catch (cause) {
      setActionError(message(cause));
    } finally {
      setAction(null);
    }
  }
  async function saveSettings(
    kind: "runtime" | "providers" | "knowledge",
    version: number,
    value: Record<string, unknown>,
  ) {
    if (!key) return;
    if (kind === "runtime") await updateRuntimeSettings(key, version, value);
    else if (kind === "providers")
      await updateProviderSettings(key, version, value);
    else await updateKnowledgeSettings(key, version, value);
    await client.invalidateQueries({ queryKey: ["admin-settings", key, kind] });
  }

  if (!key) return <ConnectPage />;
  if (runtime.isPending)
    return (
      <div className="admin-gate">
        <LoaderCircle className="admin-spin" size={25} />
        <h1>Checking administrator access…</h1>
      </div>
    );
  if (runtime.isError)
    return (
      <div className="admin-gate">
        <Shield size={28} />
        <h1>
          {runtime.error instanceof ApiClientError &&
          runtime.error.status === 403
            ? "Administrator access required."
            : "Administrator status unavailable."}
        </h1>
        <p>{message(runtime.error)}</p>
        <Button asChild variant="secondary">
          <Link to="/app/providers">
            View providers <ArrowRight size={16} />
          </Link>
        </Button>
      </div>
    );

  const snapshot = runtime.data;
  const selectedModel = models.data?.items.find((item) => item.id === modelId);
  return (
    <div className="admin-page">
      <ConnectPage compact />
      <header className="admin-heading">
        <div>
          <span className="admin-kicker">GUARDED ADMINISTRATION</span>
          <h1>Control the network.</h1>
          <p>
            Authenticated admin actions use version checks and backend
            validation. Provider credentials remain server side.
          </p>
        </div>
        <Shield size={35} aria-hidden="true" />
      </header>
      {actionError && (
        <p className="admin-error admin-banner" role="alert">
          {actionError}
        </p>
      )}
      {actionNotice && (
        <p className="admin-success admin-banner" role="status">
          {actionNotice}
        </p>
      )}
      <section className="admin-panel" aria-labelledby="admin-runtime-title">
        <div className="admin-panel-head">
          <div>
            <span className="admin-kicker">SYSTEM</span>
            <h2 id="admin-runtime-title">Runtime and telemetry</h2>
          </div>
          <Wrench size={18} />
        </div>
        <div className="admin-stat-grid">
          <span>
            Memory{" "}
            <strong>
              {snapshot?.rss_bytes == null
                ? "Unknown"
                : `${display(snapshot.rss_bytes / 1024 / 1024, 1)} MB`}
            </strong>
          </span>
          <span>
            Memory pressure{" "}
            <strong>{snapshot?.memory_pressure ? "Active" : "Clear"}</strong>
          </span>
          <span>
            Inflight <strong>{display(snapshot?.inflight_requests)}</strong>
          </span>
          <span>
            Running jobs <strong>{display(snapshot?.running_jobs)}</strong>
          </span>
          <span>
            Event loop lag{" "}
            <strong>
              {snapshot?.event_loop_lag_ms == null
                ? "Unknown"
                : `${display(snapshot.event_loop_lag_ms, 1)} ms`}
            </strong>
          </span>
          <span>
            Jobs paused <strong>{snapshot?.jobs_paused ? "Yes" : "No"}</strong>
          </span>
          <span>
            Process connections{" "}
            <strong>{display(snapshot?.open_connections)}</strong>
          </span>
          <span>
            Uptime <strong>{display(snapshot?.uptime_seconds, 0)} s</strong>
          </span>
        </div>
        <div className="admin-stat-grid">
          <span>
            Storage objects <strong>{display(storage.data?.objects)}</strong>
          </span>
          <span>
            Storage bytes{" "}
            <strong>{display(storage.data?.storage_bytes)}</strong>
          </span>
          <span>
            Langfuse{" "}
            <strong>
              {telemetry.data
                ? telemetry.data.configured
                  ? "Configured"
                  : "Not configured"
                : "Unknown"}
            </strong>
          </span>
          <span>
            Telemetry source{" "}
            <strong>{telemetry.data?.source_of_truth ?? "Unknown"}</strong>
          </span>
        </div>
        {storage.isError && (
          <p className="admin-error">Storage: {message(storage.error)}</p>
        )}
        {telemetry.isError && (
          <p className="admin-error">Telemetry: {message(telemetry.error)}</p>
        )}
        {telemetry.data && (
          <details>
            <summary>Telemetry delivery counts</summary>
            <ResultDetails value={telemetry.data.delivery_counts} />
          </details>
        )}
      </section>
      <section className="admin-panel" aria-labelledby="admin-models-title">
        <div className="admin-panel-head">
          <div>
            <span className="admin-kicker">DISCOVERY AND OVERRIDES</span>
            <h2 id="admin-models-title">Providers and models</h2>
          </div>
          <RefreshCw size={18} />
        </div>
        <div className="admin-actions">
          <Button
            type="button"
            variant="secondary"
            disabled={Boolean(action)}
            onClick={() =>
              void execute(
                "Model refresh",
                () => refreshModels(key),
                async () => {
                  await Promise.all([
                    client.invalidateQueries({
                      queryKey: ["catalog-models", key],
                    }),
                    client.invalidateQueries({
                      queryKey: ["provider-health", key],
                    }),
                  ]);
                },
              )
            }
          >
            Refresh all model catalogs
          </Button>
          <label>
            Provider{" "}
            <select
              value={providerName}
              onChange={(event) => setProviderName(event.target.value)}
            >
              <option value="">Choose provider</option>
              {providers.data?.map((item) => (
                <option key={item.provider} value={item.provider}>
                  {item.provider}
                </option>
              ))}
            </select>
          </label>
          <Button
            type="button"
            variant="secondary"
            disabled={!providerName || Boolean(action)}
            onClick={() =>
              void execute(
                "Provider reset",
                () => resetProvider(key, providerName),
                async () => {
                  await Promise.all([
                    client.invalidateQueries({
                      queryKey: ["catalog-models", key],
                    }),
                    client.invalidateQueries({
                      queryKey: ["provider-health", key],
                    }),
                  ]);
                },
              )
            }
          >
            Reset selected provider
          </Button>
        </div>
        <p>
          Reset clears circuit breaker and billing block state before refreshing
          the selected provider. It does not add or change credentials.
        </p>
        <label htmlFor="admin-model">
          Edit model{" "}
          <select
            id="admin-model"
            value={modelId}
            onChange={(event) => setModelId(event.target.value)}
          >
            <option value="">Select model</option>
            {models.data?.items.map((item) => (
              <option key={item.id} value={item.id}>
                {item.provider} / {item.model_id}
              </option>
            ))}
          </select>
        </label>
        {models.isError && (
          <p className="admin-error">{message(models.error)}</p>
        )}
        {selectedModel && (
          <ModelEditor
            key={selectedModel.id}
            model={selectedModel}
            keyValue={key}
            onSaved={async () => {
              await client.invalidateQueries({
                queryKey: ["catalog-models", key],
              });
            }}
          />
        )}
      </section>
      <section className="admin-panel" aria-labelledby="admin-keys-title">
        <div className="admin-panel-head">
          <div>
            <span className="admin-kicker">ACCESS</span>
            <h2 id="admin-keys-title">API keys</h2>
          </div>
          <KeyRound size={18} />
        </div>
        <p>
          New keys create a new tenant. The raw key is shown once and is not
          stored by this frontend.
        </p>
        <div className="admin-field-row">
          <label>
            Name
            <input
              value={keyName}
              onChange={(event) => setKeyName(event.target.value)}
              maxLength={100}
            />
          </label>
          <label>
            Role
            <select
              value={keyRole}
              onChange={(event) =>
                setKeyRole(event.target.value as "admin" | "user")
              }
            >
              <option value="user">User</option>
              <option value="admin">Admin</option>
            </select>
          </label>
          <Button
            type="button"
            disabled={!keyName.trim() || Boolean(action)}
            onClick={() =>
              void execute("Key creation", async () => {
                setCreated(await createApiKey(key, keyName.trim(), keyRole));
                setKeyName("");
              })
            }
          >
            Create key
          </Button>
        </div>
        {created && (
          <div className="admin-created-key">
            <span className="admin-kicker">COPY NOW — SHOWN ONCE</span>
            <p>
              {created.name} · {created.role} · tenant {created.tenant_id}
            </p>
            <code>{created.api_key}</code>
            <Button
              variant="secondary"
              type="button"
              onClick={() =>
                void navigator.clipboard.writeText(created.api_key)
              }
            >
              <Copy size={15} /> Copy key
            </Button>
            <button
              type="button"
              className="admin-inline"
              onClick={() => setCreated(null)}
            >
              Dismiss key
            </button>
          </div>
        )}
        <div className="admin-key-management">
          <h3>Known key lookup</h3>
          <p>
            The backend does not expose a key listing. Enter a key ID you have
            recorded to view retained usage or revoke it.
          </p>
          <div className="admin-field-row">
            <label>
              Key ID
              <input
                value={keyId}
                onChange={(event) => {
                  setKeyId(event.target.value);
                  setUsageLookup(null);
                  setRevokeConfirm(false);
                }}
              />
            </label>
            <label>
              Usage window
              <select
                value={usageDays}
                onChange={(event) => setUsageDays(Number(event.target.value))}
              >
                <option value={7}>7 days</option>
                <option value={30}>30 days</option>
                <option value={90}>90 days</option>
              </select>
            </label>
            <Button
              type="button"
              variant="secondary"
              disabled={!keyId.trim()}
              onClick={() => setUsageLookup(keyId.trim())}
            >
              View usage
            </Button>
          </div>
          {usage.isPending && usageLookup && (
            <p className="admin-muted">Loading usage…</p>
          )}
          {usage.isError && (
            <p className="admin-error">{message(usage.error)}</p>
          )}
          {usage.data && (
            <div className="admin-stat-grid">
              <span>
                Requests <strong>{usage.data.requests}</strong>
              </span>
              <span>
                Input / output tokens{" "}
                <strong>
                  {usage.data.usage_complete_requests === 0 &&
                  usage.data.requests > 0
                    ? "Unknown"
                    : `${usage.data.tokens_in} / ${usage.data.tokens_out}${usage.data.usage_complete_requests < usage.data.requests ? " (partial)" : ""}`}
                </strong>
              </span>
              <span>
                Equivalent cost{" "}
                <strong>
                  {usage.data.cost_sample_count
                    ? `${display(usage.data.cost_usd_eq, 6)} USD${usage.data.cost_sample_count < usage.data.requests ? " (partial)" : ""}`
                    : "Unknown"}
                </strong>
              </span>
              <span>
                Retention{" "}
                <strong>
                  {usage.data.retention_limited ? "Limited window" : "Full"}
                </strong>
              </span>
            </div>
          )}
          <div className="admin-actions">
            {!revokeConfirm ? (
              <Button
                type="button"
                variant="secondary"
                disabled={!keyId.trim()}
                onClick={() => setRevokeConfirm(true)}
              >
                Revoke known key
              </Button>
            ) : (
              <>
                <span>Revoke {keyId}? This cannot be undone.</span>
                <Button
                  type="button"
                  variant="secondary"
                  className="admin-danger"
                  disabled={Boolean(action)}
                  onClick={() =>
                    void execute("Key revocation", async () => {
                      await revokeApiKey(key, keyId.trim());
                      setRevokeConfirm(false);
                      setUsageLookup(null);
                    })
                  }
                >
                  Confirm revoke
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  onClick={() => setRevokeConfirm(false)}
                >
                  Cancel
                </Button>
              </>
            )}
          </div>
        </div>
      </section>
      <section className="admin-panel" aria-labelledby="admin-settings-title">
        <div className="admin-panel-head">
          <div>
            <span className="admin-kicker">VERSIONED CONFIGURATION</span>
            <h2 id="admin-settings-title">Settings</h2>
          </div>
        </div>
        <p>
          Settings are read from the backend. A save submits the complete
          document with its current version; conflicts require a fresh read.
        </p>
        <div className="admin-settings-grid">
          {(
            [
              ["Runtime", "runtime", runtimeSettings],
              ["Provider policy", "providers", providerSettings],
              ["Knowledge base", "knowledge", knowledgeSettings],
            ] as const
          ).map(([title, kind, query]) => (
            <div key={kind}>
              {query.isPending ? (
                <p className="admin-muted">Loading {title.toLowerCase()}…</p>
              ) : query.isError ? (
                <p className="admin-error">
                  {title}: {message(query.error)}
                </p>
              ) : (
                <SettingsEditor
                  key={`${kind}-${query.data?.version}`}
                  title={title}
                  settings={query.data}
                  onSave={(version, value) =>
                    saveSettings(kind, version, value)
                  }
                />
              )}
            </div>
          ))}
        </div>
      </section>
      <section
        className="admin-panel"
        aria-labelledby="admin-maintenance-title"
      >
        <div className="admin-panel-head">
          <div>
            <span className="admin-kicker">MAINTENANCE AND SIMULATION</span>
            <h2 id="admin-maintenance-title">Operational actions</h2>
          </div>
        </div>
        <div className="admin-maintenance-grid">
          <div>
            <h3>Calibration</h3>
            <p>
              Train a new confidence calibrator from available labeled evidence.
            </p>
            <Button
              type="button"
              variant="secondary"
              disabled={Boolean(action)}
              onClick={() =>
                void execute("Calibration retrain", async () => {
                  const job = await retrainCalibration(key);
                  setCalibrationJobId(job.job_id);
                })
              }
            >
              Start retraining
            </Button>
            {calibrationJobId && (
              <p>
                Job {calibrationJobId}:{" "}
                {calibrationJob.data?.status ?? "Loading"}
                {calibrationJob.data?.reason
                  ? ` · ${calibrationJob.data.reason}`
                  : ""}
              </p>
            )}
          </div>
          <div>
            <h3>Chaos simulation</h3>
            <p>
              Temporary provider breaker or latency simulation. Use only while
              testing.
            </p>
            <label>
              Provider
              <select
                value={providerName}
                onChange={(event) => setProviderName(event.target.value)}
              >
                <option value="">Choose provider</option>
                {providers.data?.map((item) => (
                  <option key={item.provider} value={item.provider}>
                    {item.provider}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Mode
              <select
                value={chaosMode}
                onChange={(event) =>
                  setChaosMode(event.target.value as typeof chaosMode)
                }
              >
                <option value="off">Off</option>
                <option value="open">Open breaker</option>
                <option value="latency">Add latency</option>
              </select>
            </label>
            <div className="admin-field-row">
              <label>
                Duration (minutes)
                <input
                  type="number"
                  min="1"
                  max="30"
                  step="1"
                  value={chaosDuration}
                  onChange={(event) =>
                    setChaosDuration(Number(event.target.value))
                  }
                />
              </label>
              {chaosMode === "latency" && (
                <label>
                  Latency (ms)
                  <input
                    type="number"
                    min="1"
                    max="30000"
                    step="1"
                    value={chaosLatency}
                    onChange={(event) =>
                      setChaosLatency(Number(event.target.value))
                    }
                  />
                </label>
              )}
            </div>
            <Button
              type="button"
              variant="secondary"
              disabled={!providerName || Boolean(action)}
              onClick={() =>
                void execute(
                  "Chaos update",
                  () =>
                    setChaos(
                      key,
                      providerName,
                      chaosMode,
                      chaosDuration,
                      chaosMode === "latency" ? chaosLatency : 0,
                    ),
                  async () => {
                    await client.invalidateQueries({
                      queryKey: ["admin-chaos", key],
                    });
                  },
                )
              }
            >
              Apply simulation
            </Button>
            {chaos.isError && (
              <p className="admin-error">{message(chaos.error)}</p>
            )}
            {chaos.data?.items.length ? (
              <ResultDetails value={chaos.data.items} />
            ) : (
              <p>No active simulations.</p>
            )}
          </div>
          <div>
            <h3>Cache clear</h3>
            <p>Delete retained cached entries in the selected scope.</p>
            <label>
              Scope
              <select
                value={cacheScope}
                onChange={(event) => {
                  setCacheScope(event.target.value as typeof cacheScope);
                  setCacheConfirm(false);
                }}
              >
                <option value="semantic">Semantic cache</option>
                <option value="query_memory">Query memory</option>
                <option value="tool">Tool cache</option>
                <option value="all">All caches</option>
              </select>
            </label>
            {!cacheConfirm ? (
              <Button
                variant="secondary"
                type="button"
                onClick={() => setCacheConfirm(true)}
              >
                Review cache clear
              </Button>
            ) : (
              <div className="admin-actions">
                <span>Clear {cacheScope} entries?</span>
                <Button
                  variant="secondary"
                  className="admin-danger"
                  type="button"
                  disabled={Boolean(action)}
                  onClick={() =>
                    void execute("Cache clear", async () => {
                      await clearCache(key, cacheScope);
                      setCacheConfirm(false);
                    })
                  }
                >
                  Confirm clear
                </Button>
                <Button
                  variant="ghost"
                  type="button"
                  onClick={() => setCacheConfirm(false)}
                >
                  Cancel
                </Button>
              </div>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}

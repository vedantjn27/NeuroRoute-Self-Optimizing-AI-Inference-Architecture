import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Cpu, RefreshCw, Server } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { ApiClientError } from "@/lib/api";
import {
  getCatalogModels,
  getProviderHealth,
  type CatalogModel,
} from "@/lib/providers";
import { useSession } from "@/lib/session";

import "@/providers.css";

function number(value: number | null | undefined, digits = 0) {
  return value == null || !Number.isFinite(value)
    ? "Unknown"
    : value.toLocaleString(undefined, { maximumFractionDigits: digits });
}
function message(error: unknown) {
  return error instanceof ApiClientError
    ? error.message
    : "Provider data could not be loaded.";
}

function ModelDetail({ model }: { model: CatalogModel }) {
  return (
    <div className="provider-model-detail">
      <div className="provider-title-row">
        <div>
          <span className="provider-kicker">MODEL DETAIL</span>
          <h3>{model.model_id}</h3>
          <p>
            {model.provider} · {model.id}
          </p>
        </div>
        <span
          className={`provider-pill ${model.available && model.enabled ? "is-good" : "is-muted"}`}
        >
          {model.available && model.enabled
            ? "Enabled and discovered"
            : model.enabled
              ? "Unavailable"
              : "Disabled"}
        </span>
      </div>
      <div className="provider-detail-grid">
        <span>
          Tier <strong>{model.tier ?? "Unknown"}</strong>
        </span>
        <span>
          Family <strong>{model.family ?? "Unknown"}</strong>
        </span>
        <span>
          Context window <strong>{number(model.context_window)}</strong>
        </span>
        <span>
          Fallback only <strong>{model.fallback_only ? "Yes" : "No"}</strong>
        </span>
        <span>
          Input price / million tokens{" "}
          <strong>
            {model.price_in_per_mtok == null
              ? "Unknown"
              : `${number(model.price_in_per_mtok, 6)} USD`}
          </strong>
        </span>
        <span>
          Output price / million tokens{" "}
          <strong>
            {model.price_out_per_mtok == null
              ? "Unknown"
              : `${number(model.price_out_per_mtok, 6)} USD`}
          </strong>
        </span>
        <span>
          Rate limits{" "}
          <strong>
            {[
              model.limits?.rpm && `${model.limits.rpm} RPM`,
              model.limits?.tpm && `${model.limits.tpm} TPM`,
              model.limits?.rpd && `${model.limits.rpd} RPD`,
            ]
              .filter(Boolean)
              .join(" · ") || "Not specified"}
          </strong>
        </span>
        <span>
          Discovered{" "}
          <strong>
            {model.discovered_at
              ? new Date(model.discovered_at).toLocaleString()
              : "Unknown"}
          </strong>
        </span>
      </div>
      <p>
        Capabilities:{" "}
        {model.capabilities.length
          ? model.capabilities.join(", ")
          : "None reported"}
      </p>
      <p>
        Reference price source: {model.price_source ?? "Not supplied"}. These
        prices estimate equivalent cost; they are not billed spend.
      </p>
      {model.admin_overrides?.length ? (
        <p>Administrator overrides: {model.admin_overrides.join(", ")}</p>
      ) : null}
      <Button asChild variant="secondary">
        <Link to={`/app/admin?model=${encodeURIComponent(model.id)}`}>
          Open admin controls <ArrowRight size={15} />
        </Link>
      </Button>
    </div>
  );
}

export function ProvidersPage() {
  const { key } = useSession();
  const client = useQueryClient();
  const [provider, setProvider] = useState("");
  const [capability, setCapability] = useState("");
  const [availability, setAvailability] = useState("");
  const [text, setText] = useState("");
  const [selected, setSelected] = useState("");
  const health = useQuery({
    queryKey: ["provider-health", key],
    queryFn: ({ signal }) => getProviderHealth(key!, signal),
    enabled: Boolean(key),
  });
  const catalog = useQuery({
    queryKey: ["catalog-models", key],
    queryFn: ({ signal }) => getCatalogModels(key!, signal),
    enabled: Boolean(key),
  });

  if (!key)
    return (
      <div className="provider-gate">
        <span className="provider-kicker">PROVIDER NETWORK</span>
        <h1>Connect to inspect the network.</h1>
        <p>Provider health and model discovery require a NeuroRoute API key.</p>
        <Button asChild>
          <Link to="/app/connect">
            Connect API key <ArrowRight size={16} />
          </Link>
        </Button>
      </div>
    );

  const models = catalog.data?.items ?? [];
  const filtered = models.filter(
    (model) =>
      (!provider || model.provider === provider) &&
      (!capability || model.capabilities.includes(capability)) &&
      (!availability ||
        (availability === "available"
          ? model.available && model.enabled
          : availability === "disabled"
            ? !model.enabled
            : !model.available)) &&
      (!text.trim() ||
        `${model.provider} ${model.model_id} ${model.family ?? ""}`
          .toLowerCase()
          .includes(text.trim().toLowerCase())),
  );
  const selectedModel = models.find((model) => model.id === selected);
  const capabilities = [
    ...new Set(models.flatMap((model) => model.capabilities)),
  ].sort();
  return (
    <div className="provider-page">
      <header className="provider-heading">
        <div>
          <span className="provider-kicker">PROVIDER NETWORK</span>
          <h1>See the live catalog.</h1>
          <p>
            Inspect authenticated provider discovery, circuit breakers, observed
            latency, quota signals, and model metadata.
          </p>
        </div>
        <Button
          variant="secondary"
          type="button"
          onClick={() =>
            void Promise.all([
              client.invalidateQueries({ queryKey: ["provider-health", key] }),
              client.invalidateQueries({ queryKey: ["catalog-models", key] }),
            ])
          }
        >
          <RefreshCw size={16} /> Refresh
        </Button>
      </header>
      <section
        className="provider-panel"
        aria-labelledby="provider-health-title"
      >
        <div className="provider-panel-head">
          <div>
            <span className="provider-kicker">CONNECTION HEALTH</span>
            <h2 id="provider-health-title">Providers</h2>
          </div>
          <Server size={19} />
        </div>
        {health.isPending && (
          <p className="provider-muted">Loading provider health…</p>
        )}
        {health.isError && (
          <p className="provider-error" role="alert">
            {message(health.error)}
          </p>
        )}
        {health.data?.length === 0 && (
          <p className="provider-muted">
            No providers are available right now.
          </p>
        )}
        <div className="provider-health-grid">
          {health.data?.map((item) => (
            <article key={item.provider}>
              <div className="provider-title-row">
                <h3>{item.provider}</h3>
                <span
                  className={`provider-pill ${item.status === "available" ? "is-good" : "is-bad"}`}
                >
                  {item.status}
                </span>
              </div>
              <p>
                {item.reason ?? "Authenticated catalog available"}
                {item.fallback_only ? " · fallback only" : ""}
              </p>
              <div className="provider-health-metrics">
                <span>
                  Models{" "}
                  <strong>{item.model_count ?? item.models.length}</strong>
                </span>
                <span>
                  Discovery{" "}
                  <strong>{item.discovery_fresh ? "Fresh" : "Stale"}</strong>
                </span>
                <span>
                  Breaker <strong>{item.breaker}</strong>
                </span>
                <span>
                  Quota remaining{" "}
                  <strong>
                    {item.quota.remaining_fraction == null
                      ? "Unknown"
                      : `${(item.quota.remaining_fraction * 100).toFixed(1)}%`}
                  </strong>
                </span>
              </div>
              <details>
                <summary>Model health samples</summary>
                {item.models.length ? (
                  <div className="provider-health-models">
                    {item.models.map((model) => (
                      <div key={model.model_id}>
                        <strong>{model.model_id}</strong>
                        <span>
                          {model.ok} ok / {model.errors} errors
                        </span>
                        <span>
                          p95 {number(model.latency_p95_ms)} ms ·{" "}
                          {model.samples} samples
                        </span>
                        <span>Breaker {model.breaker}</span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p>No inference samples reported.</p>
                )}
              </details>
              <small>{item.health_basis}</small>
            </article>
          ))}
        </div>
      </section>
      <section
        className="provider-panel"
        aria-labelledby="provider-models-title"
      >
        <div className="provider-panel-head">
          <div>
            <span className="provider-kicker">MODEL DISCOVERY</span>
            <h2 id="provider-models-title">Model catalog</h2>
          </div>
          <Cpu size={19} />
        </div>
        {catalog.data?.reason && (
          <p className="provider-muted">Discovery: {catalog.data.reason}</p>
        )}
        <div className="provider-filters">
          <label>
            Search{" "}
            <input
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder="Provider, model, or family"
            />
          </label>
          <label>
            Provider{" "}
            <select
              value={provider}
              onChange={(event) => setProvider(event.target.value)}
            >
              <option value="">All</option>
              {[...new Set(models.map((model) => model.provider))]
                .sort()
                .map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
            </select>
          </label>
          <label>
            Capability{" "}
            <select
              value={capability}
              onChange={(event) => setCapability(event.target.value)}
            >
              <option value="">All</option>
              {capabilities.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Availability{" "}
            <select
              value={availability}
              onChange={(event) => setAvailability(event.target.value)}
            >
              <option value="">All</option>
              <option value="available">Available and enabled</option>
              <option value="unavailable">Unavailable</option>
              <option value="disabled">Disabled</option>
            </select>
          </label>
        </div>
        {catalog.isPending && <p className="provider-muted">Loading models…</p>}
        {catalog.isError && (
          <p className="provider-error" role="alert">
            {message(catalog.error)}
          </p>
        )}
        {!catalog.isPending && !catalog.isError && filtered.length === 0 && (
          <p className="provider-muted">No models match these filters.</p>
        )}
        <p className="provider-muted">
          {filtered.length} of {models.length} discovered models shown.
        </p>
        <div className="provider-model-list">
          {filtered.map((model) => (
            <button
              key={model.id}
              type="button"
              className={selected === model.id ? "is-active" : ""}
              onClick={() => setSelected(model.id)}
            >
              <span>
                <strong>{model.model_id}</strong>
                <small>{model.provider}</small>
              </span>
              <span
                className={`provider-pill ${model.available && model.enabled ? "is-good" : "is-muted"}`}
              >
                {!model.enabled
                  ? "Disabled"
                  : !model.available
                    ? "Unavailable"
                    : model.fallback_only
                      ? "Fallback"
                      : "Available"}
              </span>
              <span className="provider-model-tags">
                {model.capabilities.join(" · ") || "No capabilities"}
              </span>
            </button>
          ))}
        </div>
        {selectedModel && <ModelDetail model={selectedModel} />}
      </section>
    </div>
  );
}

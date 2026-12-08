# Environment and account setup

Edit `backend/.env` locally. Keep `.env.example` free of credentials. Both contain `#`
reference comments; comment colors are controlled by the editor's dotenv syntax and theme.
Do not paste credentials into chat, commit them, or copy backend secrets to frontend code.

## Required account values

### MONGODB_URI

1. Sign in to [MongoDB Atlas](https://cloud.mongodb.com/) and create a project and cluster.
2. Create a **database user** with read/write access to the `neuroroute` database. This is
   different from your Atlas account. Generate and save a strong password in your password manager.
3. In Network Access, allow your current development public IP.
4. Select the cluster's **Connect > Drivers** flow, choose Python, and copy the connection URI.
5. Replace the username/password placeholders with the database user's credentials. Percent-encode
   reserved characters in credentials as described in the MongoDB connection-string documentation.
6. Paste the completed URI into `MONGODB_URI` in `.env`. Keep `MONGODB_DB=neuroroute` unless
   intentionally selecting a different database.

Sources: [Atlas connection instructions](https://www.mongodb.com/docs/atlas/driver-connection/),
[connection string format](https://www.mongodb.com/docs/manual/reference/connection-string/).
Phase 6 uses a queryable Atlas Vector Search index; see [knowledge-base setup](KNOWLEDGE_BASE.md).
For deployment, configure the actual hosting service's outbound IP ranges when available;
do not assume unrestricted `0.0.0.0/0` access is required.

### GROQ_API_KEY

Sign in to [Groq API Keys](https://console.groq.com/keys), create a project key, copy it,
and set `GROQ_API_KEY`. The same account key can support text and audio capabilities
where available. See [the official quickstart](https://console.groq.com/docs/quickstart).

### GEMINI_API_KEY

Open [Google AI Studio API Keys](https://aistudio.google.com/apikey), select/create a
Google Cloud project, and create an API key. Set `GEMINI_API_KEY`. Follow the current
key type and restriction guidance in [Google's key documentation](https://ai.google.dev/gemini-api/docs/api-key).
Account eligibility and model availability must be checked in your account.

## Already generated locally

`ADMIN_API_KEY` was populated using `secrets.token_urlsafe(48)` (384 bits of random input).
The value stays in `.env` and has not been printed. Startup bootstraps an
admin identity, storing a hash rather than the raw key in MongoDB. Never embed it in a
public frontend build; ordinary clients will receive scoped keys.

JWT authentication is not part of the approved specification. No unused JWT secret or
pretend long-lived JWT has been generated. If signed sessions are introduced in a later
approved phase, generate their signing secret then and define expiry and rotation.

## Optional values

Leave these empty until you need the integration. Provider discovery automatically finds
configured Mistral and OpenRouter accounts. OpenRouter is restricted to free-model
fallback use. Tavily search is active in Phase 7 when its key is configured.
Langfuse trace mirroring starts automatically when both Langfuse keys are configured.

| Variable | Where to obtain it |
|---|---|
| `MISTRAL_API_KEY` | Mistral console/workspace API Keys; follow [Mistral's key setup](https://docs.mistral.ai/getting-started/quickstarts/studio/activate-and-generate-api-key). |
| `OPENROUTER_API_KEY` | [OpenRouter key settings](https://openrouter.ai/settings/keys); see [quickstart](https://openrouter.ai/docs/quickstart). |
| `TAVILY_API_KEY` | [Tavily dashboard](https://app.tavily.com/), API Keys; see [key creation](https://help.tavily.com/articles/9170796666-how-can-i-create-an-api-key). |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | [Langfuse Cloud](https://cloud.langfuse.com/), Project > Settings > API Keys; [documentation](https://langfuse.com/faq/all/where-are-langfuse-api-keys). |
| `LANGFUSE_BASE_URL` | Set to `https://cloud.langfuse.com` for your EU project. No backslash before the colon. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Leave blank. Langfuse Cloud Hobby is the selected trace service; a separate OTLP collector is not configured. |

Provider prices, free eligibility, model capabilities, and quotas are not guaranteed by this
guide. The registry discovers available models and retains unknown metadata as
unknown. Reference prices and limits require sourced, configurable values.

## Values that are not secrets

`CORS_ORIGINS` is a JSON array of exact frontend origins, including scheme and port.
The user selected `["*"]` to allow all browser origins. The middleware uses
`allow_credentials=False` and explicitly allow the `Authorization` request header.
Cookie-based cross-origin credentials are not enabled. Explicit origin lists remain supported. `APP_ENV` is `production`, `development`, or `test`.
`LOG_LEVEL`, Mongo connection timeout, and pool size are bootstrap operational settings.
Runtime routing policy lives in MongoDB, seeded from `config/defaults.yaml`.

## Validate without revealing credentials

From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m scripts.check_config
```

Only field names and error categories are printed. Success checks local configuration
shape, not network access or validity of external accounts.
Environment variables override `.env`; changing `.env` will not override a stale value in
your shell. The loader resolves `.env` relative to the backend directory, not the shell's
current directory.

When deploying, enter secrets into the host's secret/environment settings; do not upload `.env`.

## Selected observability service

Use Langfuse Cloud Hobby for optional trace mirroring; MongoDB remains the source of truth.
Check the current [Hobby plan](https://langfuse.com/pricing) for usage and retention limits.
OpenTelemetry is the instrumentation/export standard; Langfuse supports it, so these are
not mutually exclusive products. No separate paid collector is needed for this design.
Use [the EU base URL](https://langfuse.com/security/data-regions) matching your project.
The backend sends bounded completed-trace previews and measured node usage through
Langfuse's current OTLP/HTTP endpoint. A MongoDB outbox retries delivery without delaying
inference; `GET /v1/admin/telemetry` reports delivery counts. Equivalent reference costs
are stored as metadata, not as actual billed cost. `OTEL_EXPORTER_OTLP_ENDPOINT` stays blank
because no separate collector is required. No Langfuse SDK dependency is installed.

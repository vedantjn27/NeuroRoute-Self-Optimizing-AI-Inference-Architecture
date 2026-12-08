# NeuroRoute backend

Python 3.12 and uv. Run the following commands from this directory.

## Initial setup

```powershell
uv venv .venv --python 3.12
uv sync --frozen
uv run python -m scripts.bootstrap_env
```

The local environment was created before dependency installation. The bootstrap command
creates `.env` only when absent and never replaces existing credentials. It generates a
48-byte random bootstrap admin key using Python's cryptographic secrets API.

Fill the required account credentials using [the environment guide](docs/ENVIRONMENT.md).
Then validate configuration without making network calls:

```powershell
uv run python -m scripts.check_config
```

This exits with status 1 while required credentials are missing. Provider credentials
are never printed. Start the service from this directory:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

`GET /health` checks process liveness without the database. `GET /ready` requires
MongoDB and fresh eligible provider discovery. Admin runtime, settings and API key routes
require `Authorization: Bearer <ADMIN_API_KEY>`. Keys are stored as hashes in MongoDB.
Created keys are shown once. Runtime settings updates require the current version.

## Automatic routing

Text requests first receive a tenant-scoped indexed-source probe without a model call.
Selected `doc_ids` always restrict retrieval to those documents. Explicit
`search_knowledge: true`, a source reference, or a meaningful match in the ready
knowledge base triggers hybrid retrieval. Ordinary short requests use one direct
generation plan: they skip the optional LLM estimator, semantic cache embedding,
query-memory embedding, and optional verification. An eligible catalog model marked
`small` is tried first; learned routing can rank eligible small models when outcome
evidence exists, with normal provider fallback if one fails. Required citations,
confidence policies, risk, media, tools, and more involved prompts retain the adaptive
path. Direct answers have no measured confidence until independently checked.

The lexical source probe can miss semantic paraphrases. A document selection or
`search_knowledge: true` is the explicit way to require KB retrieval for those cases.

Browser accounts use `POST /v1/auth/signup` and `POST /v1/auth/login` with an email
and a password of at least 12 characters. Passwords use salted scrypt hashes;
revocable account sessions are stored as token hashes and expire after seven days.
`GET /v1/auth/me` validates a session and `POST /v1/auth/logout` revokes it.
Account sessions have user access to their own tenant. Administrator API keys
remain separate and are required for system controls.

`GET /v1/reports/review?days=30` returns a tenant-scoped review snapshot.
`GET /v1/reports/review.pdf` and `.xlsx` produce structured reports with measured
charts and tables. The report covers completed feature paths, model routing,
confidence, shadow evaluation, benchmarks, knowledge, provider health, and recent
traces. It excludes prompt and answer text; missing evidence is labeled.

Phase 3 provider/model APIs and live-check results are described in
[the provider guide](docs/PROVIDERS.md). Phase 4 adds explicit single-node text inference
and tenant-scoped trace history; see [the inference guide](docs/INFERENCE.md).
Phase 5 adds [automatic routing, graphs and SSE](docs/ORCHESTRATION.md), with versioned
orchestration settings, cancellation and bounded parallel execution.
Phase 6 adds [knowledge-base ingestion, hybrid retrieval, and cited inference](docs/KNOWLEDGE_BASE.md).
Phase 7 adds [guarded tools, live web retrieval, speech transcription, and image understanding](docs/TOOLS_AND_MEDIA.md).
Phase 8 adds [independent verification, confidence signals, and budgeted escalation](docs/CONFIDENCE.md).
Phase 9 adds [learned routing, delayed feedback, answer caching, and query memory](docs/LEARNING.md).
Phase 10 adds [shadow evaluation and measured analytics](docs/SHADOW_AND_ANALYTICS.md).
Phase 11 adds [benchmarks, calibration, replay, compatibility, and metering](docs/BENCHMARKS_AND_COMPAT.md).
Phase 12 adds a [dry-run plan preview](docs/ORCHESTRATION.md), benchmark pause/resume,
[optional Langfuse mirroring](docs/ENVIRONMENT.md), and a
[specification audit](docs/IMPLEMENTATION_AUDIT.md).

Run the local HTTP foundation check without model calls:

```powershell
.\.venv\Scripts\python.exe -m scripts.verify_foundation
```

## Development checks

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

Unit tests use isolated synthetic configuration and HTTP mocks when needed; runtime code
must use real provider results. The isolated Atlas integration test requires a separate test database.
Live tests must be explicitly enabled and may consume provider quota. The Atlas
integration test requires a separate `NEUROROUTE_TEST_MONGODB_URI` credential with
permission to create and drop a temporary test database, plus `--run-atlas-test`.
The app credential is scoped to the configured database. Do not widen it just for tests.

## Dependencies

`pyproject.toml` declares dependencies; `uv.lock` pins the complete resolution.
`requirements.txt` is the production export; `requirements-dev.txt` includes development tools.
After an approved dependency change, update both exports:

```powershell
uv lock
uv sync --frozen
uv export --frozen --no-dev --no-emit-project --no-hashes --output-file requirements.txt
uv export --frozen --no-emit-project --no-hashes --output-file requirements-dev.txt
```

Copy the production export to the repository root after regeneration. The root
`requirements.txt` is an exact copy, and both exports deliberately omit per-package
hashes while retaining version pins.

Alternatively install the exported requirements into an already created virtual environment:

```powershell
uv pip install --python .venv/Scripts/python.exe -r requirements-dev.txt
```

Do not install the full LangChain package, Motor, local ML models, pandas, SciPy, or
scikit-learn. Provider calls use HTTP adapters. Langfuse trace mirroring uses the
supported OTLP/HTTP JSON endpoint with the existing `httpx` dependency. Parsing and
symbolic packages are lazy-imported by their consumers.

## Deployment boundary

The [Render blueprint](../render.yaml) and [deployment guide](docs/DEPLOYMENT.md)
configure a single backend web service. The frontend remains separate.
The repository targets the specification's constrained host, but Render describes free
instances as unsuitable for production applications. Production availability requires an
appropriate hosting plan: https://render.com/docs/free.

Phase 2 measured idle **application** RSS: **80.9 MiB** on local Windows/Python 3.12,
after Atlas initialization and an authenticated HTTP request. Recheck the idle and
parallel-request peak on the target Linux host before deployment.
Gates remain idle below approximately 250 MB and peak below approximately 400 MB.
Phase 3 measured **83.86 MiB** after provider discovery and authenticated HTTP checks.

Phase 12 local Windows/Python 3.12 load check: three distinct concurrent live requests
completed successfully; idle RSS was **116.86 MiB** and sampled peak RSS was
**119.09 MiB**. This does not measure Render/Linux startup or sustained traffic.

Persistence belongs in MongoDB, never the ephemeral service filesystem. Keep `.gitignore`
updated whenever new tooling, generated artifacts, or local credentials are introduced.

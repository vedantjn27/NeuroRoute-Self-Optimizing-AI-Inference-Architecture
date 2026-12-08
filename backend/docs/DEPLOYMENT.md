# Render backend deployment

The [Blueprint](../../render.yaml) describes one Python web service rooted in `backend/`.
It pins Python 3.12 through `backend/.python-version`, installs the locked production
dependency set, and starts one Uvicorn worker on Render's `$PORT`. The frontend is a
separate project and is not deployed by this Blueprint.

## Prepare accounts and secrets

1. Put this repository in a Git host connected to Render. This local workspace currently
   has no Git repository or remote, so deployment requires that external setup.
2. In Atlas, create a least-privilege database user and configure network access for the
   Render service's **actual outbound CIDR ranges** shown in its dashboard. See
   [Render outbound bandwidth/IP guidance](https://render.com/docs/outbound-ip-addresses)
   and [Atlas IP access lists](https://www.mongodb.com/docs/atlas/security/ip-access-list/).
3. Create a Render Blueprint from the repository. Enter `MONGODB_URI`, `GROQ_API_KEY`,
   `GEMINI_API_KEY` and `ADMIN_API_KEY` as secret values when prompted. Enter optional
   `OPENROUTER_API_KEY` and the paired Langfuse keys only when using those services.
   Never commit or upload `backend/.env`. Render's `sync: false` prompts for secrets
   when the Blueprint is first created; subsequent secret changes belong in the Render
   dashboard. See [Blueprint specification](https://render.com/docs/blueprint-spec).
4. Wait for `/health` to pass, then check `/ready`. `/health` checks process liveness;
   `/ready` confirms MongoDB and eligible provider discovery. Use an admin bearer key
   to check `/v1/admin/runtime` and `/v1/admin/telemetry`.

`CORS_ORIGINS` is configured as `["*"]` as requested. It permits browser requests
from any origin while cookie credentials remain disabled. Keep administrator and
provider secrets out of any public frontend build.

## Operating limits

Render's [free web services](https://render.com/docs/free) spin down after inactivity
and have an ephemeral filesystem. MongoDB holds traces, jobs and runtime settings;
local files are not used for durable application state. Free service availability and
cold starts do not meet a production uptime target. Select a paid plan and measure
on the target Linux instance before promising production traffic or latency.

The bounded Phase 12 local Windows/Python 3.12 check completed three distinct
concurrent live inference requests. Idle RSS was 116.86 MiB and sampled peak RSS
119.09 MiB. These numbers are not Render measurements. `python -m scripts.load_check`
can repeat the check using real configured providers, and `python -m scripts.check_config`
checks local configuration without printing secrets.

Langfuse trace mirroring is optional. With both keys present, completed trace previews
and node usage are sent to the configured Cloud OTLP/HTTP endpoint using a durable,
bounded MongoDB outbox. The existing local configuration accepted a live test trace.
`OTEL_EXPORTER_OTLP_ENDPOINT` is unused because there is no separate collector.

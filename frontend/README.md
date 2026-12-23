# NeuroRoute frontend

React, TypeScript, Vite, Tailwind CSS, and local shadcn-style UI components. React Router and TanStack Query provide navigation and server state. Motion, React Three Fiber, Drei, and Recharts power the landing experience and dashboard visualizations.

## Run locally

1. Copy `.env.example` to `.env` and adjust `DEV_API_TARGET` if FastAPI uses another port.
2. Run the backend separately from `backend/`.
3. Run `npm install` and `npm run dev` from `frontend/`.

Vite proxies `/api/*` to the local backend in development. Production builds load the public Render API origin from `.env.production`, so the Vercel frontend calls the deployed backend. `VITE_API_BASE_URL` can be overridden in Vercel project settings before a new build. The backend currently allows cross-origin Bearer requests.

Sign up or sign in to access the dashboard. The browser retains the revocable account session in tab-scoped session storage and validates it with `/v1/auth/me` on refresh. The Connection screen accepts an **administrator API key** only for system controls, verifies it with `/v1/admin/runtime`, and holds it in React memory until refresh. Never put backend provider secrets or credentials in `VITE_` variables. Dashboard health cards read `/health` and `/ready`.

## Commands

```text
npm run dev
npm run typecheck
npm run lint
npm run test
npm run build
```

## Production build preparation

Run `npm run build`; the static output is `dist/`. Host that directory on a static
web server and configure unknown application paths such as `/app/playground` to
serve `index.html`, so direct links and refreshes reach React Router. Set
`VITE_API_BASE_URL` to the public backend origin when the services are hosted
separately, then rebuild: Vite embeds this public setting at build time. For the
current Render deployment, `.env.production` already sets that origin. On Vercel,
set the project **Root Directory** to `frontend`; its `vercel.json` serves
`index.html` for React Router paths. If Vercel already has a `VITE_API_BASE_URL`
environment variable, set it to the Render origin or remove it before rebuilding.
The backend must be reachable over HTTPS from the browser for an HTTPS frontend.
Keep all provider, database, Langfuse, admin, and user API keys out of frontend
build variables. No deployment is performed by the frontend build.

Asset sources, preparation commands, and neural model attribution are in [`media/README.md`](media/README.md). The prepared media are in `public/media`.

The landing page has five scroll sections, a muted video backdrop, an interactive neural GLB, and a static fallback for reduced motion or unavailable WebGL. The 3D code loads only on the landing route. The console exposes Overview, Playground, Execution traces, Analytics, Review reports, Knowledge base, Benchmarks, Providers & models, Administration, and Connection. The owner will perform final laptop and mobile visual acceptance.
The Playground tab connects to `/v1/infer`, `/v1/infer/stream`, `/v1/plan`, `/v1/models`, and `/v1/feedback`. It supports text, image, audio file, and browser microphone requests. The microphone requires browser permission and a secure origin (localhost works locally). It can upload a KB document in the composer and select it after ingestion. Policy controls include provider allow/deny, equivalent cost and confidence limits, abstention, and a device profile. The live graph follows SSE events; recorded decisions and budget details load from the resulting trace.
The Execution traces tab connects to `/v1/traces`, trace detail/events/replay routes, and `/v1/compare`. It shows recorded graph versions and node attempts, ordered events, text replay with a routing-mode or editable policy JSON override, side-by-side trace comparison, paired adaptive/baseline evaluation, and raw JSON export. The paired evaluation can consume provider quota and requires an eligible live baseline and judge.
The Analytics tab queries `/v1/analytics/*` for actual request trends, model calls, routing decisions, calibration, paired savings, and plan shapes. Cost is equivalent reference cost, never billed spend. Unknown or incomplete measurements are labeled rather than estimated in the browser.
Review reports query `/v1/reports/review` and download PDF or Excel from `/v1/reports/review.pdf` and `/v1/reports/review.xlsx`. The report uses tenant data for the selected period, marks missing evidence and truncated samples, and excludes user prompts and answers. Charts and tables use recorded measurements. Trace and benchmark JSON remain available as explicit technical downloads; response panels display labeled data.
The Knowledge base tab uploads or accepts dropped TXT, PDF, and DOCX documents, polls durable ingestion jobs, lists document status, searches indexed chunks, and deletes sources. Ready sources can be selected and sent into Playground inference as `doc_ids` for grounded answers. The backend enforces upload and parsing limits.
The Benchmarks tab submits inline items, JSONL files, or mapped Hugging Face slices to `/v1/benchmarks`. It shows durable progress, pause/resume, judged and unjudged results, category quality, paired savings, per-item links to execution traces, and complete paginated JSON/CSV export. Runs can consume provider quota.

The console has dark and light themes. Tab-scoped session storage holds the account session; local storage holds only the nonsecret theme preference. API errors appear in toasts as well as feature-level messages. The landing page retains its cinematic dark design in either console theme.
Providers & models shows live authenticated provider status, circuit breakers, quota observations, model health samples, and discovered model metadata. Administration requires a backend admin key and exposes model overrides, versioned settings, key operations, runtime/telemetry/storage status, calibration, chaos simulation, and cache maintenance. A new API key belongs to a new tenant and is displayed only once. The backend does not expose a key listing, so usage lookup and revocation require a known key ID.

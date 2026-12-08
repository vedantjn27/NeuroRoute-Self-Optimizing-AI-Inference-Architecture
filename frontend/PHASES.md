# Frontend delivery phases

The user requires approval before starting each phase. Do not treat approval for one phase as approval for the next. All application data must come from backend responses; illustrations must never be presented as measured results. Desktop and mobile layouts, keyboard access, and reduced motion behavior are required throughout.

| Phase | Scope |
| --- | --- |
| 1 | Inspect and prepare the supplied model, video, artwork, attribution, and responsive fallbacks. Complete. |
| 2 | React/Vite/TypeScript app, Tailwind tokens, local UI primitives, routing, API client, connection flow, responsive shell. Complete. |
| 3 | Cinematic, scroll-driven landing experience with interactive GLB, video, accessible static fallback, and mobile adaptation. Implemented; browser visual acceptance remains open because the browser host was unavailable. |
| 4 | Text, image, and audio playground with real inference, SSE, policy controls, and request result states. Implemented; live browser/backend acceptance remains for integration testing. |
| 5 | Execution graph, plans, traces, events, replay, and comparison views. Implemented; live browser/backend acceptance remains for integration testing. |
| 6 | Analytics and actual usage visualizations, including unknown-value handling. Implemented; live browser/backend acceptance remains for integration testing. |
| 7 | Knowledge base upload, ingestion progress, search, and document management. Implemented; live browser/backend acceptance remains for integration testing. |
| 8 | Benchmark submission, job status, and results. Implemented; live browser/backend acceptance remains for integration testing. |
| 9 | Provider/model views and guarded administration. Implemented; live browser/backend acceptance remains for integration testing. |
| 10 | End-to-end integration, accessibility, responsive polish, performance, and deployment preparation. Code preparation complete; owner-led visual and live acceptance pending. |

The dashboard gains a dedicated feature tab when its real backend integration is implemented. Phase 2 exposes Overview and Connection only, so navigation never leads to an unfinished feature page. The API key is verified with the backend and kept in memory for the current page lifetime. Provider credentials and admin secrets stay in the backend.

## Phase 3 verification

The five-section landing page uses the prepared media, desktop/mobile GLBs, scroll-controlled scene transitions, pointer/keyboard rotation, and a static reduced-motion fallback. `npm run build`, `npm run lint`, and local HTTP checks for the landing route and referenced media pass. The 3D library is split into a landing-only chunk. Browser screenshots and interaction checks at laptop and phone sizes remain to be performed when browser access is available; do not claim visual overlap or contrast has been fully verified from static checks alone.

## Phase 4 verification

The Playground tab sends text as JSON and image/audio as multipart to the backend. It supports optional model selection from live discovery, routing policy, guarded calculator/symbolic requests, dry-run plans, SSE progress and cancellation, final result/usage/confidence/citations, and feedback. Six transport contract tests cover JSON headers, image and audio multipart encoding, SSE split chunks and errors, and model pagination. Lint and the production build pass. A local HTTP smoke check returned 200 for `/app/playground` and its referenced artwork. Live request acceptance and exact responsive visual checks remain for final integration testing.

## Phase 5 verification

The Execution traces tab reads tenant-scoped trace history, detail, versioned plans, node attempts, and paginated events. Plan dependencies generate an interactive graph. Text replay creates a new trace; media replay is disabled because the backend does not retain uploads. The page also compares any two loaded traces and submits a new text request to the backend's paired adaptive/baseline endpoint. All result metrics come from backend responses; unavailable values remain unknown. Nine total frontend tests, lint, the production build, and local HTTP checks for the route and module pass. Browser visual and live backend acceptance remain for final integration testing.

## Phase 6 verification

The Analytics tab reads all seven tenant-scoped analytics endpoints: overview, timeseries, models, bandit, calibration, savings, and pathways. Window and chart metric controls query the backend; no plotted result is fabricated. Incomplete totals, unknown provider quota, insufficient paired samples, sample truncation, and missing feedback labels have explicit UI states. Eleven total frontend tests, lint, the production build, and local HTTP checks for the route and module pass. Browser visual and live backend acceptance remain for final integration testing.

## Phase 7 verification

The Knowledge base tab sends TXT, PDF, and DOCX as multipart to `/v1/kb/documents`, displays document state and the durable `/v1/jobs/{job_id}` ingestion progress, searches ready chunks through `/v1/kb/search`, and deletes documents with an inline confirmation. Ready document selection links into the Playground, which sends `doc_ids` in text inference and dry-run requests. Search scores are labeled as retrieval rank fusion, not answer confidence. Fourteen total frontend tests, lint, the production build, and local HTTP checks for the route and module pass. Browser visual and live backend acceptance remain for final integration testing.

## Phase 8 verification

The Benchmarks tab submits inline items, JSONL uploads, or a mapped Hugging Face dataset slice with selected routing modes and supported scoring strategy. It reads durable run history and detail, polls active progress, pauses/resumes runs, and shows backend-measured category quality, paired metrics, item outcomes, and adaptive trace links. Unjudged outcomes and insufficient paired data remain explicit. Seventeen total frontend tests, lint, the production build, and local HTTP route/module checks pass. Browser visual and live backend acceptance remain for final integration testing.

## Phase 9 verification

The Providers & models tab reads authenticated provider health, quota observations, breakers, inference samples, and the full paginated model catalog. The Administration tab probes `/v1/admin/runtime` before loading any admin data or controls; a user key receives the backend 403 gate. Admin controls cover discovery refresh, provider reset, model overrides, versioned runtime/provider/knowledge settings, key creation/revocation and retained usage lookup, storage/telemetry, calibration retraining, chaos simulation, and confirmed cache clear. Raw created keys are shown once in browser memory, and the frontend never receives provider credentials. Twenty total frontend tests, lint, the production build, and local HTTP checks for both routes and modules pass. Browser visual and live backend acceptance remain for final integration testing.

## Phase 10 verification

The mobile sidebar is hidden from keyboard navigation while closed, scrolls when the viewport is short, and moves focus to its close control when opened. Escape closes it and returns focus to the menu button. The landing scene caches section measurements instead of reading layout on every animation frame. Production build and static hosting instructions are in the frontend README. TypeScript, lint, 20 frontend tests, and the production build pass. Backend tests pass (145 passed, one optional Atlas test skipped), and configuration syntax validates. The first sandboxed `/ready` check returned 503; a later MongoDB ping and `/ready` check outside the network sandbox succeeded. Read-only API acceptance is recorded below. The owner elected to perform laptop/mobile visual and interaction testing and report changes. No deployment was performed.

## Integration audit against the written frontend specification

On 2026-12-05, a read-only MongoDB ping succeeded outside the sandbox. With the backend initialized, the Vite `/api` proxy returned 200 for `/health`, `/ready`, model discovery, provider health, traces, all seven analytics routes, knowledge document listing, benchmark listing, admin runtime/settings/storage/telemetry, and `/v1/plan`. No inference or state-changing endpoint was exercised in this smoke check. Frontend TypeScript, lint, 20 tests, and the production build passed in the initial audit. Dashboard numbers are read from API responses; the landing architecture illustration and explanatory copy are static design content, not represented as measurements.

The follow-up phase approved by the owner adds the remaining supported interface paths: microphone recording through the audio upload endpoint, in-composer KB upload and attachment after ingestion, drag-and-drop KB upload, provider/cost/abstention/device policy controls, a live SSE graph and meters, recorded trace decisions and budget evidence, confidence signal and edge-advice views, feedback comments, replay routing-mode and editable-policy overrides, raw trace JSON export, benchmark CSV/JSON export, a console light theme, and API error toasts. Benchmark CSV escapes formulas from external data. New frontend checks pass: TypeScript, lint, 23 tests, and production build. Backend checks pass: 145 tests with one optional Atlas test skipped, configuration validation, and Ruff after the node-finished SSE latency field was added.

The interface still depends on live provider availability, a ready knowledge document, and sufficient evaluation data for some results. Replay can use the original policy, a routing-mode override, or an edited copy of the stored policy JSON validated by the backend. Live graph fields follow backend SSE events, and historical details come from the persisted trace. Local model execution is not implemented by the backend; offline device mode surfaces the backend's explicit unverified edge advice. The owner will perform laptop/mobile visual and interaction acceptance. No deployment was performed.
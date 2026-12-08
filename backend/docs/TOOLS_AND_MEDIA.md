# Phase 7: tools, web retrieval, audio and image understanding

Phase 7 accepts JSON text requests and multipart media requests at `POST /v1/infer`
and `POST /v1/infer/stream`. All routes require a bearer API key. Settings and model
choices live in MongoDB under the versioned `tools` settings document; `GET` and
`PUT /v1/tools/admin/settings` require an administrator key. The fresh database seed
leaves vision and speech models unset. The current project selects a live discovered
Gemini vision model and Groq speech transcription model. The existing Gemini, Groq,
and Tavily keys suffice; no new `.env` key was introduced.

## Inference inputs

JSON requests may include a guarded tool request:

```json
{
  "text": "Give the value of the supplied expression.",
  "tool": {"name": "calculator", "expression": "(144 / 12) + 7"}
}
```

For symbolic work, use `name: "symbolic"`, an `action` of `solve`,
`differentiate`, `integrate`, or `simplify`, and an expression in the declared
single-letter variable (default `x`). The supported grammar is deliberately small;
arbitrary Python, attribute access, and dynamic imports are rejected. Symbolic work
runs in a killable process, one at a time, within the configured deadline. Roots
returned by `solve` are substituted into the original equation for verification.

Multipart requests accept `image` and/or `audio` files and optional fields `text`,
`policy`, `doc_ids`, `tool`, and `stream`. `policy`, `doc_ids`, and `tool` are JSON
strings. The backend supplies a configurable default question if `text` is blank.
Images support validated PNG, JPEG, and WebP up to the configured byte and pixel
limits. Audio supports WAV, MP3, FLAC, Ogg, WebM, and M4A up to the configured byte
limit; WAV headers and duration are checked. Invalid content is rejected before a
provider call. Media bytes are not stored in traces or MongoDB.

The configured vision model describes image evidence through Gemini inline image
data. Groq Whisper transcribes audio. These preprocessing calls are recorded as
`vision_describe` and `stt` nodes, including provider, model, latency and any usage
the provider reports. The answer graph then receives the observations as data,
alongside any retrieved document or web excerpts. Model selection remains dynamic
through the provider registry and versioned settings. OpenRouter free models are
text-generation fallback only; image and audio preprocessing use their own adapters.

## Web and direct tools

Time-sensitive text requests can search through Tavily using the configured key.
Web results are bounded, cached for a short configurable interval by tenant and
query, and passed to generation as untrusted excerpts. Answers cite result IDs such
as `[web:0]`; citation responses include the source URL. If evidence is required
but unavailable, inference abstains. Citation IDs are validated against retrieved
results, while semantic claim verification remains Phase 8.

Explicit authenticated tool routes are available:

- `POST /v1/tools/calculate` with `{"expression": "(12+3)/5"}`.
- `POST /v1/tools/symbolic` with `{"action": "solve", "expression": "x*x-4"}`.
- `POST /v1/tools/web-search` with `{"query": "..."}`.
- `POST /v1/tools/fetch` with `{"url": "https://..."}`.
- `POST /v1/tools/wikipedia` with `{"title": "..."}`.

The URL fetch tool permits HTTPS on port 443 only. It resolves the host, rejects
every nonpublic result, connects to a validated IP while preserving certificate
verification for the original hostname, refuses redirects, and caps time, bytes,
content type, and extracted text. Wikipedia uses its summary API when reachable;
where Wikimedia blocks this deployment environment, a Tavily result restricted
to `en.wikipedia.org` is returned and marked `source_method: "search_snippet"`.

Operational bounds and prompts are in `config/defaults.yaml` and can be changed
with the versioned admin endpoint. The current project's selected vision model is
`gemini-3.5-flash-lite`, verified with a real image request; speech uses
`whisper-large-v3-turbo`, verified with a CC0 spoken WAV. These IDs are values in
MongoDB, not application code. Google documents a free tier for Gemini 3.5
Flash-Lite [here](https://ai.google.dev/gemini-api/docs/pricing); Groq documents
Whisper transcription [here](https://console.groq.com/docs/speech-to-text).

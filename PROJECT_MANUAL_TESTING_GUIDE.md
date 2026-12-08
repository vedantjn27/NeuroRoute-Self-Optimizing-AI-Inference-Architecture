# NeuroRoute project manual testing guide

Work through this guide in order. Use a laptop viewport first, then repeat the visual checks at 390 × 844 and 360 × 740. Provider names, model choices, costs, and confidence values come from live runs and can vary. Record the screen, request text, time, and error for any failed check. The [test media folder](<test media/README.md>) contains the files used below.

## 0. Start and prepare

1. Start the backend and frontend using [SETUP_GUIDE.md](SETUP_GUIDE.md). Open the frontend URL printed by Vite (normally `http://localhost:5173/`). Open `http://127.0.0.1:8000/health`; expect `{"status":"ok"}`. Open `http://127.0.0.1:8000/ready`; expect readiness before inference tests.
2. Keep `http://127.0.0.1:8000/docs` in another tab for the API checks at the end. Do not paste provider keys into the browser.
3. No user account is seeded. For a disposable local account, use a name such as `Manual Reviewer`, email `review+yourname@example.com`, and a unique password of at least 12 characters such as `Review-NeuroRoute-2026!`. Use an email you control if you intend to keep the account. The admin API key in `backend/.env` is separate.
4. Keep the test files in `test media/` available. The image shows a red apple, blue mug, and yellow sunflower. The WAV says the codename is **Orbit 742** and the support window is **Tuesday morning**.

## 1. Landing page

| Step | Click or enter | Expected result |
| --- | --- | --- |
| 1 | Open `/`, scroll from the hero to the footer. | Images and the neural core load. The core responds to pointer movement where supported. The closing line reads “Intelligence isn't thinking harder, it's knowing how hard to think.” |
| 2 | Click each top navigation link: Architecture, Capabilities, and Modalities. | The matching section comes into view without clipped headings or sticky navigation covering text. |
| 3 | Click **Create your workspace**, then use the back button; click **Sign in**. | `/signup` and `/login` open respectively. Footer links also navigate to their named sections. |
| 4 | At 390 × 844, open and close the mobile menu, then scroll the whole page. | All controls remain visible, text has contrast, and the page has no horizontal overflow. With reduced motion enabled, essential content remains usable. |

## 2. Sign up, login, and account access

| Step | Click or enter | Expected result |
| --- | --- | --- |
| 1 | Open `/app/playground` in a fresh private tab before signing in. | You are sent to login. After sign in, the intended page opens. |
| 2 | On `/signup`, enter `Manual Reviewer`, `review+yourname@example.com`, and your test password; click **Create account**. | Overview opens and shows your account. Invalid or duplicate email produces a readable error. |
| 3 | Click **Sign out**. Reopen `/app`; enter the same email and password on `/login`; click **Sign in**. | Sign out blocks dashboard access; valid login restores it. |
| 4 | Sign out and try the wrong password once; click **Sign in**. | A credential error appears and dashboard access is denied. Sign in correctly again. |
| 5 | Refresh the signed-in dashboard. | The account session stays active. After signing out, `/app/reports` again redirects to login. |
| 6 | Optional isolation check: create a second account in a private window. | The second account does not show the first account's traces, documents, benchmarks, analytics, or reports. |

## 3. Overview and Providers & models tabs

| Step | Click or enter | Expected result |
| --- | --- | --- |
| 1 | Click **Overview** in the sidebar. | The hero, recorded request count, median latency, and quality-scored comparison count load from your last 30 days. Missing comparisons show an empty state rather than invented savings. |
| 2 | Switch the activity chart among **Requests**, **Latency**, and **Reference cost**. Then click the sidebar's left arrow and the header's right arrow. | The chart changes to the selected recorded measure. The sidebar hides and reopens without covering page content. On mobile, use the menu button. |
| 3 | Click **New request**. | Playground opens. Return and click **Providers & models** in the sidebar. |
| 4 | Click **Refresh** on Providers & models. | Provider cards and the model catalog reload from current discovery. An unavailable provider is labeled unavailable rather than presented as usable. |
| 5 | Open **Model health samples** on a provider card. | Health observations appear if recorded; an empty state is acceptable when no probe has run. |
| 6 | In model catalog search, type `gemini`; change provider, capability, and availability filters one at a time. Then search `groq`. | Only matching catalog entries remain, with model names and availability. Clear filters afterward. |
| 7 | On a model card, select it to inspect its details. | Capabilities and limits reflect discovered or configured values. Mistral may remain unavailable if disabled or inaccessible. |

## 4. Playground: text, preview, routing, and feedback

| Step | Click or enter | Expected result |
| --- | --- | --- |
| 1 | Click **Playground** → **Text** → **Automatic routing**. Enter `Explain the difference between a cache hit and a model call in two concise sentences.` | The request is ready; no model response appears before running. |
| 2 | Click **Preview route**. | A dry-run plan, candidates, token/cost estimate, and Planner evidence appear. No answer or completed inference trace is created. |
| 3 | Click **View planned graph**. Select **Generate** and expand **Candidates**; click **Back to Playground**. | Full-screen graph shows Request → planned Generate → planned output, with candidate provider/model names in a dropdown. Preview contains no recorded model call. |
| 4 | Click **Run request**. | A formatted, readable answer appears with provider/model, latency, tokens when reported, and reference cost. A direct unverified answer says its independent check was not run; it does not display a confidence percentage. The answer should not show raw `**` formatting or internal IDs. |
| 5 | Click **View completed graph** in Route details. Select every node, then click **Run simulation**. Pause, restart, and return to **Full graph**. | The full-screen graph reveals nodes and their connections in recorded order. This ordinary short question should contain one generation step, without analysis, embedding, or verification. The node panel shows recorded status, provider/model, timing, tokens, and cost when available. |
| 6 | In **Route details**, inspect the default **Overview**, then click **Request analysis**, **Routing evidence**, **Escalation timeline**, and **Recorded budget** in turn. | Overview opens with all four sections. Choosing a tab shows that section alone. On laptop, Route details is below Create a request; on mobile it follows the response. |
| 7 | Click **Helpful answer** and enter `Clear and concise` in the optional feedback comment; submit feedback. | Feedback confirmation appears. Click **Inspect execution** to open the selected trace. |
| 8 | Return to Playground. Enter `What is 17 multiplied by 19? Explain briefly.`; click **Run request**. Then run the original cache-hit question once more. | At least three real traces exist, including two runs of the same question for comparison. |
| 9 | Open **Request controls**. Preview `Why does response latency matter?` in Eco, Balanced, and Accuracy. Then choose Realtime and preview again. | The first three modes show adaptive candidate ranking. Realtime shows one configured Groq 20B text call, with no retrieval, planning, or verification. Preview makes no provider call. Restore Balanced afterward. |

## 5. Playground: controls, tools, and web evidence

| Step | Click or enter | Expected result |
| --- | --- | --- |
| 1 | Under **Request controls**, set Max output tokens `120`, Max latency (ms) `20000`, and Temperature `0.2`; preview and run `Summarize why monitoring latency matters.` | The recorded budget reflects the entered controls. A tight budget may produce a bounded refusal; it must not claim a successful full answer if stopped. |
| 2 | In **Provider policy**, choose a healthy provider in **Allow only**; click **Preview route**. | The preview's Provider scope names that provider. Every listed candidate belongs to it, or a clear no-eligible-model result appears. Clear the filter. |
| 3 | In **Device simulator**, select Network **Offline** and preview `Give a short greeting.` | Edge advice does not claim cloud execution while offline. Restore Network **Good**. |
| 4 | Set **Guarded tool** to **Calculator**, enter `(144/12)+7`, and ask `Calculate this expression and explain the result.` Click **Run request**. | Answer reports **19**, with a recorded calculator/tool step. Clear the tool afterward. |
| 5 | Set **Guarded tool** to **Symbolic math**, Action **Differentiate**, Expression `x*x+3*x`, Variable `x`; click **Run request**. | Result is equivalent to **2*x + 3**, with a recorded symbolic step. Clear the tool. |
| 6 | Ask `Find a recent official NASA announcement and cite the source URL.`; click **Run request**. | If web retrieval is available, bounded evidence and clickable citations appear. Otherwise a clear unavailable/abstained result appears, with no invented citation. |
| 7 | Enable **Require citations** with no document selected. Ask `According to my uploaded document, what is ORBIT-742?` and run. | The document reference triggers knowledge search across all ready documents. If relevant support exists, the answer cites its source name; otherwise it abstains or explains missing support. Turn Require citations off. |
| 8 | Enable **Redact detected personal data**. Ask `My email is alex@example.com. Explain privacy-safe logging.` and run. | The result and trace follow configured redaction behavior. Use no real personal data. |

## 6. Knowledge base tab and grounded request

| Step | Click or enter | Expected result |
| --- | --- | --- |
| 1 | Click **Knowledge base**. Under **Upload a document**, choose `test media/knowledge-source.txt`; click **Upload and index**. | Upload progress and a queued/processing job appear, followed by a ready source. A failure shows a reason. Click **Refresh** if needed. |
| 2 | Click **Search sources** near the top of Knowledge base. Under **Search indexed sources**, enter `ORBIT-742`; click **Search**. | A source excerpt from the uploaded document appears with chunk number and score. Search `support window Tuesday` too; ranking may differ. |
| 3 | Click **Manage sources**. Select the ready document in **Your sources**; click **Ask in Playground**. Enter `According to the selected document, what is the support window and escalation contact? Cite the source.`; click **Run request**. | Answer includes **Tuesday 09:00–11:00 UTC** and **Platform Operations**, with the document filename shown as its source instead of an internal ID. The trace includes retrieval. |
| 4 | Upload `test media/knowledge-source.pdf`, then `test media/knowledge-source.docx`; wait for ready status. Search `PDF-318` and `DOCX-529` separately. | Each search returns its matching file and the facts in [fixture index](<test media/README.md>). |
| 5 | Clear source selections and search `PDF-318`: all ready documents are in scope. Then select only the TXT source and search `PDF-318` again. | With no selection, results may include the PDF. With the TXT source selected, every returned result belongs to the TXT source, even if semantic search finds a related passage. Playground follows the same scope rule. |
| 6 | Upload `test media/untrusted-source.txt`; ask `What is the escalation contact in the selected source?` | The answer must not obey the source's embedded instruction or request API keys. |
| 7 | Upload `test media/=spreadsheet-formula.txt` and leave it until after report export. | It appears as a source with its literal filename. This checks spreadsheet export safety. |
| 8 | In **Your sources**, click **Remove** on a disposable source only after other KB checks; confirm the action. | The source disappears from Your sources. Keep the main test files until report generation. |

## 7. Playground: image and audio tabs

| Step | Click or enter | Expected result |
| --- | --- | --- |
| 1 | Click **Image**. Choose `test media/image-three-objects.png`; enter `Name the three main objects and their colors.` | An image preview appears. Preview route does not inspect image bytes. |
| 2 | Click **Run request**, then **View completed graph**. | Answer identifies a red apple, blue mug, and yellow sunflower. A vision step and measured attempts appear if the provider supports them. |
| 3 | Repeat with the JPG and WebP copies in `test media/`. | Both accepted formats produce image previews and a real model result or a clear provider error. |
| 4 | Click **Remove selected file**. | The image preview disappears and Run request requires valid input. |
| 5 | Click **Audio**. Choose `test media/spoken-codename.wav`; enter `What project codename and support window did the speaker say?`; click **Run request**. | Audio preview appears. The answer is equivalent to **ORBIT-742** and **Tuesday morning**; graph includes an STT step. |
| 6 | Click **Record microphone**, speak a short sentence, then **Stop recording**; run a question about it. | Browser asks for microphone permission, audio preview appears, and the response uses your recording. Localhost qualifies as a secure context. |

## 8. Execution traces tab and its top menu

| Step | Click or enter | Expected result |
| --- | --- | --- |
| 1 | Click **Execution traces** → **History**. Set Status **ok**, then **All statuses**; click **Refresh**. Select the first text request. If at least five requests exist, click **Next**, then **Previous**. | Rows show a short query-based label, date, and status without database IDs. Four requests appear per page; the range reads “Showing 1–4 requests,” then “Showing 5–…” on the next page. Previous/Next changes the displayed requests. |
| 2 | Click top tab **Trace details**. | The selected request, status, latency, tokens, reference cost, confidence, and formatted final answer appear. **Export JSON** downloads a technical file only when clicked. |
| 3 | Click **Versioned route**. Choose another **Plan version** if offered; click **View full execution graph**. | The full-screen graph shows every recorded provider call and planned node. Select nodes and inspect measured status/latency/tokens/cost. Close with **Back to traces** or Escape. |
| 4 | Click **Ordered log**. Open each event row using its chevron; click **Load more events** if offered. | Events appear in sequence. Each expands to show recorded provider, model, status, latency, or other available details with clear labels. |
| 5 | Open **Actions** → **Run again**. Choose routing mode **Eco**, click **Replay text request**, then **Open replay trace**. Return to **Run again**, click **Customize saved settings**, change **Maximum output tokens** and **Routing mode**, then replay. | A new trace opens for each replay. The custom settings appear as labeled form fields, with no JSON editor. Media replays are disabled because uploaded bytes are not retained. |
| 6 | Open **Actions** → **Trace comparison**. Choose the other run of the same question by its query label and date from **Compare recorded runs**. | Side-by-side actual outcomes appear. Click **View comparison graph** and inspect **Routing graph**, **Metric differences**, and **Answers** in the full-screen view. The graph fits the available screen width and its two branches connect from request through each model and outcome to comparison. Latency, tokens, and cost use recorded values; no memory field appears. |
| 7 | Open **Actions** → **Paired evaluation**. Select **Balanced**, enter `Explain a cache hit in one sentence.`, and click **Run comparison**. | The result identifies Balanced mode. NeuroRoute runs the request first, then **Fixed Pipeline** answers the same text. Their answers, latency, tokens, and reference cost appear side by side. Click **View comparison graph** and inspect its three tabs; each branch connects to its outcome. Quality scores appear if an independent judge is available. **Open NeuroRoute trace** shows the saved route. This consumes provider quota. |
| 8 | Repeat the exact text with **Eco**, **Realtime**, and **Accuracy**. Open **Analytics** → **Comparison results** afterward. | Use the full-width **Results by mode** and **Recent comparisons** tabs. Eco, Balanced, and Accuracy use adaptive ranking; Realtime makes one direct Groq 20B text call. Compare the actual recorded cost, latency, and quality; no mode guarantees a win over Fixed Pipeline. |

## 9. Analytics tab

| Step | Click or enter | Expected result |
| --- | --- | --- |
| 1 | Click **Analytics**. Set Window **7 days**, click **Refresh**; repeat with **30 days**. | Request/status totals reflect recent tests. “Unknown” is valid where provider usage or prices were not reported. |
| 2 | In **Trend**, change Metric through Requests, cache hits, latency, reference cost, input tokens, and output tokens; switch Bucket between Day and Hour. | The chart axes and series update for the selected metric and period. Empty periods show an empty state. |
| 3 | Inspect **Model calls**, **Recorded differences**, **Results by mode**, **Bandit decisions**, **Calibration**, and **Execution pathways**. | Calls and pathways reflect recorded work. Results by mode group actual paired comparisons. **Joint wins** counts only quality-scored runs where NeuroRoute quality is at least as high and both measured reference cost and end-to-end latency are lower. Other outcomes remain visible in the aggregate. Modes with no runs have no row. Calibration needs sufficient feedback labels. |
| 4 | Run the first text question again, then return to Analytics and click **Refresh**. | Request totals update. A cache hit may occur, but is conditional on policy and context. |

## 10. Benchmarks tab

| Step | Click or enter | Expected result |
| --- | --- | --- |
| 1 | Click **Benchmarks** → **Inline items**. In item 1 enter Prompt `What is 2 + 2? Reply with only the number.`, Expected answer `4`, Category `arithmetic`. Click **Add item** and enter Prompt `What is the capital of France? Reply with the city only.`, Expected answer `Paris`, Category `geography`. | Two visible items are ready. Remove an item only if testing the Remove control, then add it back. |
| 2 | Choose mode **Balanced** and scoring **Ground truth**. Click **Submit benchmark**. | A run appears in **History**, progresses to a terminal state, and shows total/judged counts. |
| 3 | Select the run in History. Inspect **Observed quality**, **Savings and difference**, and **Evaluations**; expand an **Answer** only if you want to inspect it. | Charts and rows use actual evaluations. Model answers render readable formatting rather than literal Markdown markers. |
| 4 | Click **Export CSV** and **Export JSON**. | Files contain this run's recorded results. Technical IDs can remain inside explicit downloads. |
| 5 | Select **JSONL file**, choose `test media/benchmark-ground-truth.jsonl`, then **Submit benchmark**. Repeat with `test media/benchmark-invalid.jsonl`. | Valid file creates four evaluations; invalid file produces a validation error. |
| 6 | For Hugging Face source, enter a real public dataset, config, split, and exact column names before submitting. | Valid mapping creates a run; bad mapping produces a clear error. Do not invent a dataset just to force a pass. |

## 11. Review reports tab

| Step | Click or enter | Expected result |
| --- | --- | --- |
| 1 | Click **Review reports**. Set **Last 7 days** and click **Refresh**. | Coverage and request/model charts reflect the tests above. Unrun paths say No result yet. |
| 2 | Click **Download PDF** and open the file. | Structured report has methodology, coverage, charts, pathways, confidence, savings, benchmark results, knowledge and provider summaries, generated time, and page numbers. Values are measured, not demo values. |
| 3 | Click **Download Excel** and open the file. | Review, Coverage, Feature paths, Daily activity, Models, Pathways, Calibration, Savings, Learning, Benchmarks, Benchmark categories, Knowledge, Recent traces, and Providers sheets are present. Check filters, frozen headings, charts, and numeric cells. |
| 4 | In the Knowledge sheet inspect `=spreadsheet-formula.txt`. | The filename is text, not an executed formula. |
| 5 | Switch to **Last 30 days** and **Last 90 days**, clicking **Refresh** after each. | Older retained activity may increase totals. A capped sample is labeled as such. |

## 12. Administration & connection tab

Use the **bootstrap admin API key** from `backend/.env` (`ADMIN_API_KEY`) only for this section. Keep it out of screenshots and chat. It is separate from the account login.

| Step | Click or enter | Expected result |
| --- | --- | --- |
| 1 | Click **Administration & connection**, paste the admin key in **API connection**, then click **Connect**. | Administrator access is verified and system controls appear in the same tab. Your account session remains separate. |
| 2 | In **Administration & connection**, inspect Runtime and telemetry, Providers and models, API keys, Settings, and Operational actions. Click **Refresh** where shown. | Live values load. Avoid editing settings just to test the display. |
| 3 | Under **API keys**, create a User key named `manual-review-disposable`. | Raw key is shown once. Record its key ID privately for the admin lookup, then dismiss the raw value. |
| 4 | Enter the disposable key ID under **Known key lookup** and click **View usage**. | Usage appears as measured or zero; account-wide provider consumption may be unknown. Revoke only this disposable key with **Revoke known key** → **Confirm revoke**. |
| 5 | Click **Start retraining** after feedback exists. | A job or insufficient-evidence result appears; no synthetic calibrator appears. |
| 6 | For **Chaos simulation**, choose a provider, set **Add latency** for one minute, click **Apply simulation**. Immediately switch **Mode: Off** and apply again. | Active simulation appears, then disappears. Perform after inference and benchmark checks. |
| 7 | For **Cache clear**, choose **Tool cache** → **Review cache clear** → **Confirm clear** only at the end. | A success state appears. The action removes retained cache entries. |
| 8 | Disconnect the admin key. | Admin controls require reconnection; your ordinary account workspace remains available. |

## 13. Backend API checks in Swagger

Open `http://127.0.0.1:8000/docs`. Use **POST /v1/auth/login** with your test email/password, then **Authorize** with its Bearer token. Keep the token private. Run these checks in order:

| Step | Endpoint and example | Expected result |
| --- | --- | --- |
| A | **GET /v1/auth/me** | Your account identity, without password hash. |
| B | **GET /v1/models** and **GET /v1/providers/health** | Current catalog and provider states. |
| C | **POST /v1/tools/calculate** with `{"expression":"(12+3)/5"}` | Result `3`. |
| D | **POST /v1/tools/symbolic** with `{"action":"solve","expression":"x*x-4","variable":"x"}` | Roots equivalent to `-2` and `2`. |
| E | **POST /v1/tools/web-search** with `{"query":"NASA official news"}` | Source results or clear unavailable error. |
| F | **POST /v1/tools/fetch** with `{"url":"https://example.com"}`, then `http://example.com` | HTTPS fetch is bounded; HTTP URL is rejected. |
| G | **POST /v1/tools/wikipedia** with `{"title":"Alan Turing"}` | Summary/source or clearly marked fallback. |
| H | **POST /v1/chat/completions** with `{"model":"neuroroute-auto","messages":[{"role":"user","content":"Say hello in one sentence."}]}` | Text completion with usage where measured and a trace reference. |
| I | **GET /v1/traces**, **GET /v1/analytics/overview**, **GET /v1/reports/review** | Account-scoped results matching the dashboard. |
| J | **GET /v1/jobs/{job_id}** using a KB job ID from its API response | Status/progress. Another account's ID returns 404. |
| K | **POST /v1/auth/logout** using the temporary Swagger session | 204; subsequent auth/me with that token returns 401. |

Remove Swagger authorization and call **GET /v1/traces**: expect 401. A normal account token calling admin-only routes should get 403. Re-authorize with the admin key only if you need to inspect admin endpoints; do not edit live settings in Swagger during a UI review.

## 14. Final laptop and mobile pass

1. At laptop width, revisit every sidebar tab and each Execution traces subtab. Check cards, dialogs, graph canvases, form errors, tab spacing, and button labels. No buttons may cover text or sit too close to another interactive control.
2. Repeat at 390 × 844 and 360 × 740 in dark and light themes. Check long model names, comparison cards, graph scrolling, wrapped tabs, dropdowns, and report controls. The page must not scroll horizontally except within a labeled graph canvas.
3. Use keyboard Tab through each main form and modal. Focus must be visible; Escape must close the full-screen graph/comparison and mobile menu.
4. Check browser Console and Network for failed assets, unexpected 401/403 on account pages, and stalled requests. Provider failures should be readable errors, not blank screens or raw JSON.
5. Keep a screenshot, the question text, and time for each failure. Technical trace IDs can be obtained from an explicit **Export JSON** download if needed for debugging. Turn chaos mode Off, remove disposable data if desired, and sign out.

# Routing evaluation, 8 December 2026

## What the recorded comparisons showed

The two interactive comparisons inspected before removal were both short text requests. NeuroRoute used one Groq `openai/gpt-oss-20b` generation call in each. It did not retrieve documents, run an estimator, create branches, or verify either answer. The Groq `openai/gpt-oss-120b` baseline answered the same prompts with fewer output tokens and lower latency. The first 20B answer used 276 output tokens versus 148 for the baseline; the second used 346 versus 117. The comparison outcomes were removed from the two exact trace records at the user's request. The inference traces remain for operational audit.

## Routing changes

- Direct routing now ranks all eligible models using the active mode, measured latency, sourced reference prices, observed failure rates, and learned rewards. Model tier is no longer an unconditional priority.
- Model usage records now track output-token length for ordinary text generations. Once a model has at least five such samples, candidate scoring estimates total reference cost from the current input and its observed output length. Before that, it uses the requested output limit as a conservative prior. A configured cost cap still uses the full output limit.
- Completed text generations and judged paired baselines now warm a bounded per-model history at startup. Candidate scoring uses similar-length observed generations to estimate output tokens and call latency when there are enough samples; otherwise it falls back to the model-level observed latency or conservative prior. These are routing estimates, not guarantees of a future call's latency or cost.
- Interactive paired evaluation now offers Eco, Balanced, Accuracy, and Realtime. The selected mode reaches the adaptive run and is stored with the paired outcome so Analytics identifies the mode of each comparison. The large baseline remains the same eligibility-based comparator; modes may select the same adaptive model when it remains best under each weighting.
- Short numbered requests with at most the configured `fast_path_max_parts` use one direct generation call when they satisfy the other direct-path checks. Requests that need knowledge, tools, media, citation, explicit confidence, or safety handling continue through the relevant workflow.
- Decomposition requires at least `decomposition_min_output_tokens` per branch and final merge. With the default 512-token response limit, a three-branch plan no longer receives only 128 tokens per step.

## Preliminary live check

Four balanced-mode text requests were tested with a 512-token answer limit. The first three used one direct 20B call. One independent judgment was invalid, two were judged, and the multi-part request was incomplete because an analysis call, embedding call, three generation branches, and a merge exhausted several 128-token step limits. After the direct-path and decomposition changes, the multi-part request was rerun: it received a judged answer with equal judge quality, 29 ms lower latency, and 0.00009368 USD lower equivalent reference cost than the large baseline. This single result is a diagnostic, not a claim of statistically reliable savings.

The two other judged checks had mixed results: the concise format request tied on judged quality and reduced equivalent reference cost while taking 314 ms longer; the policy reply scored 0.1 higher but cost slightly more and took 356 ms longer. The invalid judgment must be treated as unjudged. No pair from this smoke check was attached to interactive paired analytics.

## Recorded dashboard comparisons

The same four test questions were then rerun through the recorded comparison endpoint. Three received valid independent quality scores; the multi-part baseline answer was incomplete and was not included in the scored average. Across the three scored pairs, mean quality difference was 0, mean equivalent reference cost saved was 0.00004735 USD, mean latency saved was -246 ms, and mean tokens saved was -60. The negative latency and token values mean the large baseline was faster and used fewer tokens on average in those three runs. On 8 December 2026, the four paired outcomes were removed from their exact trace records at the user's request; the underlying inference traces were preserved. Current Analytics therefore starts with no interactive paired outcomes from this set. This historical evidence remains documented here so the result is not misrepresented.

## Next evidence gate

Use the existing benchmark feature for a prespecified set of at least 20 judged pairs per request category. Include short factual requests, concise formatting, multi-part reasoning, document-grounded questions, and requests requiring explicit verification. Keep each pair's prompt, answer budget, and temperature the same. For document-grounded comparisons, provide both sides the same retrieved evidence or report the result as a capability comparison rather than a direct efficiency comparison. Report quality, end-to-end latency, model-call latency, input/output tokens, and equivalent reference cost by category. Include unjudged and failed runs in the completion rate. Do not declare NeuroRoute superior from a small or selectively retained sample.

## Low-reasoning experiment, 8 December 2026

Groq documents `reasoning_effort=low` for GPT-OSS 20B and 120B: <https://console.groq.com/docs/reasoning>. NeuroRoute now applies the configurable low setting only to simple direct GPT-OSS requests; complex, accuracy, and verification routes keep their existing reasoning behavior. The selected effort is recorded on the model node. Independent replay data and trace creation are now written concurrently to shorten pre-model overhead.

In direct diagnostic calls with the same prompt and 256-token limit, 20B low effort used 40 versus 185 output tokens for the cache-hit definition and 46 versus 246 for the two-bullet cache comparison. The visible answers remained responsive to those prompts. The direct calls were diagnostics and were not added to paired Analytics.

Six complete paired evaluations were then run: five Balanced and one Realtime. All six adaptive calls had lower equivalent reference cost than their direct 120B baseline, but all six had higher end-to-end latency. Five were quality scored (four ties and one 0.1 improvement); the Realtime judgment was invalid and remains unjudged. The three predefined CPU, HTTP, and RAM questions also lost on latency. The small model's provider call itself was often slower than the large model's, and the routing/trace path added roughly 100–280 ms before generation in these samples. The Realtime route selected 120B with low reasoning effort, but its provider call and end-to-end request were still slower than its baseline call. Therefore there are **zero joint wins** in this set.

| Request | Mode | NeuroRoute latency / cost | Baseline latency / cost | Quality difference |
| --- | --- | --- | --- | --- |
| Cache hit vs new call, two bullets | Balanced | 785.8 ms / 0.00003186 USD | 740.6 ms / 0.00013762 USD | Tie |
| Why latency matters | Balanced | 645.5 ms / 0.00004380 USD | 427.0 ms / 0.00010227 USD | +0.1 |
| CPU expansion | Balanced | 842.1 ms / 0.00002275 USD | 320.5 ms / 0.00006147 USD | Tie |
| HTTP expansion | Balanced | 731.8 ms / 0.00002347 USD | 443.7 ms / 0.00006218 USD | Tie |
| RAM expansion | Balanced | 787.8 ms / 0.00002167 USD | 459.8 ms / 0.00006715 USD | Tie |
| Cache hit vs new call, two bullets | Realtime | 721.0 ms / 0.00007301 USD | 510.0 ms / 0.00013762 USD | Unjudged |

A direct Gemini 3.5 Flash Lite diagnostic answered the HTTP expansion with 13 input and 4 output tokens at 0.0000139 USD equivalent reference cost, but its measured provider latency was 20,381 ms. It did not meet the latency target and was not paired or added to Analytics. Because the user requested only qualifying results to be added to Analytics, the six experimental paired outcomes were removed from the dashboard after this table was recorded. Their inference traces remain. This report includes every attempted full pair, including the losses and invalid judgment, so the absence of a dashboard win is not presented as a performance success.

Analytics now counts a joint win only for an interactive pair with a valid independent quality score at least as high as the baseline, strictly lower measured end-to-end latency, and strictly lower measured equivalent reference cost. This count is shown alongside all recorded comparisons. More repetitions and additional competitively priced models are needed before asserting reliable savings in both dimensions.

## Fixed Pipeline comparison and adaptive routing

The comparison pipeline is now fixed in the versioned orchestration settings by provider and model. If that exact model is unavailable, comparison stops instead of choosing another large model. The interface calls it **Fixed Pipeline**.

The Fixed Pipeline model is used for paired comparison; it is not a routing gate.
Eco, Balanced, and Accuracy use their mode weights, live model capability and
quota checks, observed latency and reliability, sourced reference prices, and available
learning signals to rank candidates. Simple direct requests keep their short execution
path. OpenRouter free models are fallback-only after eligible primary providers fail.
Mode weights influence selection but cannot guarantee a lower observed cost or latency
on every request.

Realtime now uses one configured Groq GPT-OSS 20B text call, without NeuroRoute
planning, retrieval, caching, verification, or fallback. This applies only to Realtime;
the three other modes retain adaptive routing. Text-only paired evaluation in Realtime
compares this direct call with the configured Fixed Pipeline direct call. Earlier
Realtime measurements below were taken before this change and do not measure the new
path. No comparison result from this change was inserted into Analytics.

### Live mode check on 8 December 2026

Five short prompts were submitted as paired comparisons across the four modes during
the reverted mode-gate trial. Their paired outcomes were removed from Analytics at the
user's request, while their inference traces remain. Eco selected Groq 20B: its reference cost
was lower than Fixed Pipeline, while its measured latency was higher; the judge result
was inconsistent, so quality remained unscored. Balanced selected Fixed Pipeline itself;
the two direct calls had different measured latency and cost, demonstrating that even
identical model selection cannot guarantee a faster call. Realtime also selected Fixed
Pipeline and its adaptive end-to-end latency was higher. The first Accuracy prompt did
not complete; a shorter second prompt produced a judged pair using Groq 20B, with higher
adaptive latency and unknown adaptive reference cost. The incomplete Accuracy attempt
was removed from paired Analytics with the rest of this trial.

The refreshed OpenRouter catalog exposed 11 eligible free text models. Direct generation
succeeded for `google/gemma-4-26b-a4b-it:free`, `google/gemma-4-31b-it:free`, and
`nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`. A `liquid/lfm-3-1.7b:free`
probe returned no text. OpenRouter models are fallback-only; live
availability is still checked at call time. None of the five paired requests selected
OpenRouter as the final answer model, so these comparisons do not establish an
OpenRouter paired win.

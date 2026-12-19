# TestSphere AI roadmap and baseline

The first release should answer two questions. Can local retrieval put the right control near the top for an unfamiliar request? Can a proposed repair preserve the user's original check without hiding a defect?

## Phases

| Phase | Suggested timing | Work and decision |
|---|---|---|
| 1. Baseline | Week 1, implemented | Trace existing execution, label synthetic tasks, record retrieval rankings and run browser variants. Preserve the reports as reference data. |
| 2. Local retrieval and RAG | Weeks 2-4 | Compare lexical ranking with local MiniLM embeddings, then combine them and evaluate reranking. Cache by project and revision, exclude sensitive fields and invalidate stale evidence. Reuse the generator. Measure hit rates, duplicate suggestions, context cost and latency. Advance only with evidence of better retrieval on unseen apps. |
| 3. Element matching | Weeks 5-7 | Generate renamed, ambiguous and absent targets. Compare role/name rules, embeddings and a trained cross-encoder. Calibrate abstention. Begin with reviewable suggestions. Measure accuracy, acceptance volume, wrong repairs and hidden defects. |
| 4. Diagnosis and quality | Weeks 8-9 | Collect reviewed root causes. Compare simple text and tree classifiers, check plan quality and requirement coverage. Keep validity independent of whether a test passed. Report macro F1 and incorrectly rejected tests. |
| 5. Visual checks | Week 10 | Compare screenshots with fixed rendering and masked dynamic regions. Measure false alarms on harmless changes and recall on layout defects before training a vision model. |
| 6. Release evaluation | Weeks 11-12 | Version code, data and models, test rollback, freeze candidates and compare on held-out apps. Measure seeded bugs caught, false passes, latency and cost per valid test. |

Defer flaky-test prediction and prioritisation until repeated historical runs exist. Consider LoRA for structured plan generation only with verified examples and an explicit cost comparison. If time is short, prioritise phases 1-3 and retain the release checks.

## Phase 1 results

Measured on synthetic single-page apps. Each has eight controls, six labelled requests and a single browser workflow with six variants. Shop and mail are development apps. Travel and tasks are validation apps. Library is reserved for final evaluation. The labels are manually specified in the repository. This small, visible split is a smoke test. Add independently labelled apps before claiming generalisation.

| Retrieval | Development | Validation | Combined |
|---|---:|---:|---:|
| Intended selector ranked first | 8/12 | 7/12 | 15/24 (62.5%) |
| Intended selector in first three | 9/12 | 10/12 | 19/24 (79.2%) |
| Mean reciprocal rank | 0.7625 | 0.7133 | 0.7379 |

One example is “Use my discount code”. The selector for “Apply coupon” ranked fourth. Compare the same request against a local embedding model. Keep the successful exact matches in the comparison too.

| Browser check across four apps | Observed |
|---|---|
| Original and cosmetic variants | 8/8 passed |
| Clearly wrong output | 4/4 caught |
| Wrong output containing expected words | 0/4 caught, four false passes |
| Same button with a new ID | 4/4 clicks failed, dependent assertions skipped |
| Removed button | 4/4 clicks failed, dependent assertions skipped |

**Correctness issue before automated repairs.** The current Playwright template uses toContainText for assert_text. “Not true: Message sent” satisfies “Message sent”. For outcomes requiring exact text, add an explicit exact-match mode and test it on these fixtures. Keep intentional substring checks available. A repair must never lower the strength of the original assertion.

The journal classified both assertion and locator failures as timeouts in these runs. Review the actual failing step and cause before turning these into training labels.

## What the benchmark measures

The regular plan path in backend/app/api/test_plans.py assembles budgeted evidence, calls generate_test_plan, grounds links and assesses the plan. The worker in backend/app/workers/tasks.py renders a Playwright spec, runs it and maps outcomes. The benchmark exercises two parts independently.

1. Retrieval calls select_relevant_project_intelligence with only a synthetic inventory and a query. It scores the ordered preserved_high_confidence_selectors list under a 512-token context allowance. Each request has one target. A missing target contributes zero to reciprocal rank. This measures evidence order, not the final selector chosen by an LLM.
2. Browser checks feed fixed navigate, click and assert_text steps through generate_playwright_test and the actual Jinja template. Chromium opens self-contained data pages. read_step_journal provides observed statuses, checked against Playwright failure counts. Expected negative cases intentionally cause Playwright failures. Missing execution data and unexpected stage failures abort scoring.

The two runs require no provider calls, credentials, target server or training. They do not exercise live generation, API authentication, queues, production databases, visual comparison or a healing model. No production code has changed.

## Repeat on Windows

From the repository root with the backend virtual environment, Node dependencies and Playwright Chromium installed, run the following in PowerShell.

```powershell
Set-Location backend
.\venv\Scripts\python.exe -m benchmarks.baseline --browser --output artifacts/dev-current.json
.\venv\Scripts\python.exe -m benchmarks.baseline --split validation --browser --output artifacts/validation-current.json
.\venv\Scripts\python.exe -m pytest -q tests/test_ai_benchmark.py
```

Omit --browser for a quick retrieval-only run. The default split is dev. Leave --split test unused while tuning. Each JSON report includes the fixture checksum, per-query rankings and, with --browser, step statuses and failure categories.

Keep [dev.json](../backend/benchmarks/dev.json) and [validation.json](../backend/benchmarks/validation.json) as snapshots. Write comparisons under backend/artifacts. Preserve fixture order because equal lexical scores can tie. If [apps.json](../backend/benchmarks/apps.json) changes, version the new dataset and rerun both the old and new approaches on identical inputs.

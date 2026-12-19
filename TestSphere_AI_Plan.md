# TestSphere AI plan | Independent review brief

## Prompt for the reviewing model

Assess this proposal for one student developer with a limited budget, 3-5 focused hours daily for 12 weeks and no guaranteed GPU. Goals are better web test accuracy, more genuine defects detected and hands-on experience training and deploying a model. Hardware, training data volume and baseline performance are unknown.

1. Rank all ten features by impact, effort, data needs and cost. Challenge my priorities.
2. Identify where rules might beat ML. Give the cheapest experiment that could disprove each major recommendation.
3. Audit false passes, data leakage, privacy, evaluation metrics and generalisation to unseen apps.
4. Return a minimum release, revised weekly schedule, acceptance tests and what to defer. State assumptions behind cost estimates. Distinguish code observations from hypotheses. Request specific source files if needed.

## Current system and proposed workflow

TestSphere converts requirements and application evidence into structured plans, executes them with Playwright and reports results. Stack includes React, Python, FastAPI, PostgreSQL, background workers and Groq/Gemini generation.

Limited source review of backend/app/services/ found these starting points:

- project_intelligence_context.py scores project evidence and fits it into a token budget. The test plan API calls this assembly step. Use this as the retrieval baseline.
- ai_service.py handles plan generation, failure explanations and alternative selectors. Preserve its structured schema.
- self_heal_service.py uses role, label, text and attribute heuristics. Optional all-MiniLM-L6-v2 compares selector strings by cosine similarity. It keeps the higher heuristic or semantic score. Scores are uncalibrated. No other tracked backend call to propose_healing() was found. Verify worker integration first.
- plan_quality.py, test_generator.py and result_mapper.py are candidates for quality checks, execution and outcome collection.

Proposed flow: retrieve project evidence, generate a plan, validate quality and duplicates, execute, compare screenshots, classify failures and suggest repairs for eligible locator errors. Report original and retried outcomes separately. Feed reviewed examples into offline training. Version datasets and models, evaluate before promotion and retain rollback.

## Five main features in proposed priority order

### 1. Project-aware retrieval-augmented generation (RAG)

For a checkout discount request, retrieve actual checkout routes, coupon logic, form controls, payment constraints and verified examples before generation.

- Chunk by component, function, route, form or requirement. Include DOM snapshots, API definitions and reviewed test history. Attach source, project and revision. Prefer current live evidence for selectors.
- Start with local all-MiniLM-L6-v2 and exact similarity on small projects. Combine PostgreSQL full-text search with pgvector for larger collections. Optionally rerank shortlisted evidence with a MiniLM Cross-Encoder. Keep the existing generator and token budget.
- Isolate projects before retrieval, exclude credentials and sensitive values, treat uploads as untrusted data and refresh stale chunks. Cache embeddings by content hash within each project.
- Compare current scoring, keyword, semantic, hybrid and reranked retrieval. Track evidence recall at k, invalid selectors, coverage, latency and tokens per valid plan. Fine-tune retrieval only if reviewed labels show persistent misses.

### 2. TestSphere Heal | Train a UI element matcher

When Login becomes Sign In, rank visible candidates using the old element, step intent, role, accessible name, attributes, nearby text, form and page context. Register is a hard negative. Include examples where the target disappeared.

- Create controlled local app variants with changed IDs, classes, labels, nesting and accessibility attributes. Add lookalikes and missing targets. Use known mappings plus human review. Initial estimate of 5,000-10,000 labelled pairs. Plot performance against dataset size before expanding.
- Compare deterministic Playwright locators, existing selector similarity, richer MiniLM embeddings and fine-tuned cross-encoder/ms-marco-MiniLM-L6-v2. Optional custom PyTorch classifier. Train on matching and nonmatching pairs.
- Filter by action compatibility. Tune acceptance and the margin over the runner-up on validation data. Start in suggestion-only mode. Abstain on missing, ambiguous or risky actions. Verify uniqueness, visibility and enabled state before approved retries. Preserve the original failure and assertion. Never weaken a test to achieve a pass.
- Measure top-1 and top-3 accuracy, precision, recall, F1, abstention, correct recoveries, missing-target rejection and false passes.

### 3. TestSphere Diagnose | Failure classification

Predict locator, timing, network, application defect, assertion, authentication, environment or generation error. Separate observed symptom from reviewed root cause. Allow unknown causes.

Use sanitised error text, action, elapsed time, visibility, HTTP status, retries, DOM changes and prior success history available at prediction time. Compare TF-IDF plus logistic regression, Random Forest or XGBoost on structured signals, then DistilBERT or a hybrid classifier if justified. Inspect class imbalance, confusion matrices, macro F1 and class recall. Route uncertain cases to review or optional LLM explanation.

### 4. Test quality prediction

Use plan checks, step count, selector availability, preconditions, route validity, assertion relevance, requirement similarity and duplicate scores. Compare existing rules against XGBoost or LightGBM with optional embeddings. Recommend accept, review, merge or regenerate with reasons.

Label correctness independently of pass/fail. A test exposing a real bug is valuable. Exclude future execution outcomes from pre-run features. Track valid tests rejected, defective tests accepted and bugs detected.

### 5. Visual regression

Capture reference and current screenshots with fixed viewport, fonts, data and animations. Mask known dynamic regions. Start with OpenCV pixel differences and SSIM. Compare pretrained ResNet features and later a Siamese network with contrastive loss on labelled pairs. Highlight changed regions. Evaluate harmless date changes against missing controls, overlap, clipping, colour changes and responsive defects. Measure defect recall and false alerts per page.

## Five additional features

6. **Duplicate detection** — Compare embeddings of intent, inputs and assertions. Preserve distinct boundary cases. Measure precision of suggested merges.
7. **Flaky test prediction** — Use LightGBM or Random Forest on repeated runs of unchanged versions, timing variance and environment history. Evaluate chronologically. Flag unstable tests without suppressing failures.
8. **Test prioritisation** — Compare recent-failure-first with learning to rank using change relevance, duration and past failures. Measure defects found under a fixed runtime budget.
9. **TestSphere-Gen, later phase** — Fine-tune for structured generation with reviewed requirement, evidence and valid output triples. Example: given invalid-login requirements and form selectors, fill synthetic credentials, submit and assert the expected error. Pilot with 2,000-5,000 verified examples if available. Consider Qwen2.5-Coder Instruct 1.5B, 3B or 7B, or Llama 3.2 3B Instruct. Use PyTorch, Transformers, PEFT, TRL and LoRA or QLoRA on suitable hardware. Keep RAG for changing project facts. Compare schema validity, execution correctness, defect detection, latency and cost against current providers.
10. **Coverage analysis** — Map requirements to scenarios and meaningful assertions with embeddings and classification. Highlight missing positive, negative and boundary checks. Validate against a human-reviewed coverage matrix.

## Benchmark and release criteria

Build local fixtures across multiple apps with reviewed requirements, correct targets, UI revisions, harmless visual changes and seeded defects. Split by app before generating variants. Keep related versions together. Freeze a held-out test set, exclude answers from retrieval and tune thresholds only on validation data.

Compare current system, RAG alone, RAG plus pretrained models, then RAG plus fine-tuned models. Change one component at a time within each stage. Hold the generator and prompt budget constant where possible. Repeat variable runs and report sample counts, uncertainty, latency and cost per valid test.

| Measure | Proposed target |
|---|---:|
| Correct first-choice selector when target exists | >=95% |
| Reviewer-approved generated cases | >=90% |
| Requirements checked by meaningful assertions | >=90% |
| Correct repairs among accepted repairs | >=98% |
| Wrong repairs among accepted repairs | <=2% |
| Failure classification macro F1 | >=0.85 |
| Redundant cases among generated cases | <=5% |

All targets are aspirational. No baseline or improvement has been measured. Repair precision and wrong-repair rate are complementary. Report acceptance volume and recovery coverage to expose excessive abstention. Track seeded defects detected, false passes, false alarms and API spend. Investigate every hidden defect before enabling automatic repair.

## 12-week roadmap

| Week | Deliverable |
|---|---|
| 1 | Trace execution, define labels, build fixtures and record baselines. |
| 2 | Extract versioned evidence, run local embeddings and suggest duplicates. |
| 3 | Integrate hybrid retrieval with project isolation and prompt budgets. |
| 4 | Evaluate reranking, retrieval relevance, plan quality and cost. |
| 5 | Create controlled UI variants, difficult negatives and absent targets. |
| 6 | Train the matcher and compare with rules and pretrained baselines. |
| 7 | Integrate suggestion-only healing and verify original assertions. |
| 8 | Pilot failure classification if enough reviewed failures exist. |
| 9 | Evaluate quality rules and supervised prediction if labels permit. |
| 10 | Build a visual regression baseline and review false alarms. |
| 11 | Track experiments, version datasets and models, test rollback. |
| 12 | Run held-out comparisons, document limitations and prepare a demo. |

**Budget fallback** — Deliver the benchmark, project-aware retrieval and suggestion-only matcher first. Reuse the existing generator and run small models locally where practical. Add diagnosis next. Defer GPU training, advanced vision and ranking until data and measured gains justify them.

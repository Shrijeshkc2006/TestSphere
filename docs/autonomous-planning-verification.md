# Autonomous test planning in TestSphere

## Using it

1. Create a project with a running URL, a source ZIP, or both. A ZIP supplies architecture evidence. A running URL supplies browser evidence. A source-only project can acquire browser evidence later through its Project Intelligence page.
2. Open **New Plan → Autonomous strategy → Generate strategy**. Generation uses the latest completed intelligence report for the project's target. Writing a requirement is optional.
3. Expand a case to see its objective, expected observation, steps, evidence IDs, validation result, and reasons. Edit a case and select **Validate changes** to rerun the local checks. **Save review** preserves the current choices for the project.
4. Select individual cases or approve valid cases in a category. Select **Create approved plan**, then **Run Tests**. The approved snapshot is immutable through the step editor. Changing the review and approving it creates a distinct execution plan.
5. Open the run and its HTML or JSON report. A rejected or undecided case counts as untested. A skipped execution step has its own status.

## Planning, validation and execution

- **Application evidence.** The existing analyzer reads source and explores a running application. The planner projects the resulting report into a bounded catalog of features, routes, form controls, unique selectors, observed API methods and paths, authentication signals, model relationships, and evidence gaps. Execution references resolve against the saved catalog. The projection omits input values and response bodies.
- **One external request per generation.** The Groq integration sends the planning prompt and structured schema to the configured model. The verified model was `openai/gpt-oss-120b`. The schema lists the available start and action IDs. A second model does not judge the results. A provider error leaves the existing review available. A new generation requested by the user makes another call.
- **Local decisions.** Python validates field types, IDs, categories, confidence range, feature membership, operation references, route transitions, final assertions and duplicate sequences. An unknown selector or impossible route sequence is invalid. An unsupported business expectation, missing independent setup or manual-only category requires review. A valid verdict certifies that a particular observation can be attempted. The browser determines whether it passes.
- **Approval.** Draft proposals and reviews belong to the project owner. The server revalidates the submitted cases before creating the approved plan. Only selected valid cases become database steps. Repeating the same approval returns the same plan. The execution metadata retains rejected and undecided cases for coverage reporting.
- **Execution.** The existing runner generates Playwright tests and groups steps by case. Autonomous runs use isolated browser contexts with restricted document navigation and HTTP methods. Cases can observe a heading, a unique control, a native email constraint, a link transition, or an observed GET response. A URL, selector, or script supplied by the model cannot become an executable instruction without a corresponding catalog operation.
- **Reporting.** The existing HTML, JSON and JUnit artifacts remain available. The HTML and JSON add proposal totals, individual decisions, category outcomes, steps for reproduction, failed observations, evidence files, and remaining gaps. On failure, the report distinguishes diagnostic evidence and a proposed investigation from a verified fix. A test's planning risk is separate from the severity of an actual product defect.

## Verification

| Check | Observed result |
|---|---|
| Full backend suite | 117 passed, 0 failed, 88 warnings. This includes 20 new autonomous-planning regression cases. |
| Frontend production build | Vite completed successfully. The main JavaScript chunk exceeded its default 500 kB warning threshold. |
| ShopSphere ZIP alone | The real upload produced a source-only intelligence report covering 91 files, zero live pages and zero analysis AI calls. |
| ShopSphere URL alone | The live analyzer visited 20 pages without a source archive. A real Groq response supplied the strategy subsequently used in the browser verification. |
| Browser review | Editing and revalidation, category approval, individual rejection, saving and reloading choices, plan creation, and dispatch all ran through the React UI. |
| Background execution | Redis and a Celery worker executed the final run. The browser received connection, run-start, step-update and run-finished events. No browser page error was observed in that verification session. |
| Final ShopSphere run | 10 generated, 10 locally valid, 9 approved, 1 rejected. All 9 executed cases and all 20 steps passed in 12.677 seconds. Nine screenshot files were verified on disk. |
| Direct worker fallback | A separate run using saved ZIP-plus-live evidence passed 9 approved cases and 19 steps. One of the 10 generated proposals required review and was rejected. |
| Production schema | The SQL migration was applied twice to a temporary SQLite database. Production PostgreSQL migration was not exercised. |

The final run covered five page observations, two navigation workflows, the native malformed-email constraint on a newsletter input, and the browser-observed GET response for `/api/categories`. The reviewer excluded the home-page heading check. The email check inspected the constraint without submitting the form. The GET check verified the observed HTTP status. Neither case establishes the behavior of the associated write endpoint.

The final run ID is `e341754c-4c08-4fc1-9332-0f0ad59ecea2`. Its [HTML report](../backend/artifacts/e341754c-4c08-4fc1-9332-0f0ad59ecea2/report.html), [JSON evidence](../backend/artifacts/e341754c-4c08-4fc1-9332-0f0ad59ecea2/report.json), and [screenshots](../backend/artifacts/e341754c-4c08-4fc1-9332-0f0ad59ecea2/screenshots) are local run artifacts. Verification used the existing ShopSphere application and database without a reseed or source edit.

## Boundaries and deployment

- Authenticated transactions, backend input rejection, permission enforcement, stress tests, active security checks and data-changing actions need separate test environments, fixtures and execution support. They can be recorded as coverage gaps or manual proposals. The approval screen enables only implemented functional checks.
- Source evidence alone can support planning. Browser execution needs a running target and matching observations. The evidence catalog and model context are bounded, so the resulting strategy samples application behavior. Reanalyze after application changes.
- DOM and API evidence can go stale between analysis and execution. A failed observation can justify investigation without establishing a product defect. The live ShopSphere demonstration exercised passing cases. Synthetic regression tests exercised failure reporting.
- The planning process needs Groq connectivity and quota. Proposals do not use a second provider or retry automatically. Rate limits and provider errors are surfaced to the reviewer.
- Development creates the new database table on startup. Existing production databases need [the schema migration](../backend/migrations/001_autonomous_strategies.sql) before enabling the endpoints. API and worker processes also need access to the same plan and report artifact directory.

## Changed files

| Area | Files |
|---|---|
| New planner, validation, reporting | `backend/app/api/autonomous.py`, `backend/app/services/autonomous_validation.py`, `backend/app/services/strategy_report.py` |
| Storage, schema, routing | `backend/app/models/__init__.py`, `backend/app/schemas/__init__.py`, `backend/app/main.py`, `backend/migrations/001_autonomous_strategies.sql` |
| Existing intelligence pipeline | `backend/app/api/project_analysis.py`, `backend/app/services/project_analyzer.py`, `backend/app/services/project_analysis_report.py` |
| Approved plan execution | `backend/app/api/test_plans.py`, `backend/app/api/test_runs.py`, `backend/app/services/test_generator.py`, `backend/app/templates/playwright_test.js.j2`, `backend/app/workers/tasks.py`, `backend/app/services/report_service.py` |
| Review and project UI | `frontend/src/components/StrategyReview.jsx`, `frontend/src/api/client.js`, `frontend/src/pages/NewPlanPage.jsx`, `frontend/src/pages/NewProjectPage.jsx`, `frontend/src/pages/PlanDetailPage.jsx`, `frontend/src/pages/ProjectDetailPage.jsx`, `frontend/src/pages/ProjectAnalysisReportPage.jsx` |
| Automated verification | `backend/tests/test_autonomous_strategy.py` |
| Implementation report | `docs/autonomous-planning-verification.md` |

# TestSphere Phase 1 implementation and verification

4 December 2026 · Baseline `565f1a745d3240fe4d912230a20444aa99b648fb` on `main`

TestSphere generated and executed a guest-cart case that checked the actual sign-in message, followed the link inside that message, and verified the login destination. All six assertions passed. Catalogue testing also exposed an important limit. A generated search test successfully clicked a submit button from the wrong form. The new validator detects that error using the form ownership reported by the browser. Other catalogue outcomes needed a more precise requirement or a reviewer. Whole-application functional coverage remains unmeasured.

## Baseline and root causes

The starting working tree was clean. The existing backend suite passed 87 tests with 73 warnings. The frontend production build completed with a bundle-size warning. Existing executor reliability work was already present in this baseline.

The earlier ShopSphere plan had 55 cases and 119 steps. Of these, 47 were navigations, 45 waits, 10 URL assertions and four visibility assertions. Only 12 cases contained an assertion of any kind. Eight cases consisted entirely of waits. A further weakness was visible in the failed category locator, the generic grid selector, the guessed authorization destination and case descriptions marked “not testable.” The report counted 107 passed steps, 10 failed and two skipped. Passing a wait or opening a route contributed to that total. [Earlier run](../backend/artifacts/ec2b259a-ff62-46fb-9459-19521e20544f/report.html)

| Cause found in the original implementation | Change |
|---|---|
| Feature detection relied on predefined commerce keywords. A route, a UI control and a database model could appear separately with little explanation of their relationship. | Build features from route rendering, control handlers, navigation edges and endpoint evidence. Record the originating file, element or route and the gaps in the inference. |
| Truncated control inventories and flat selector lists lost page-specific evidence. The cart contained two links to the same destination. | Retain the discovered route-local controls, distinct labels, match counts and scoped selectors. A known href can be grounded locally when the named link has one supported match. |
| An instruction to cover every requested scenario encouraged speculation and padding. The output format allowed descriptive prose to occupy the field the executor uses as the expected literal. | Ask for a supported objective and observable postcondition. Give the provider exact operand conventions. Validate the returned structure and place unsupported objectives in warnings. |
| A control could exist and be unique while belonging to a different form. Search produced a concrete example. | Record form ownership and submit semantics from the browser. Validate the pairing after a field edit. |
| Structural validation and selector presence could accept sleeps, repeated cases and weak outcomes. Step totals obscured which assertions actually passed. | Add a pre-execution quality gate, audit redundant wait removal, and derive run verification counts from completed step rows. |

## Architecture and evidence flow

1. The existing upload and analysis endpoints receive the archive and configured application URL. Static analysis extracts nested JSX routes, rendered components and guards, source locations, handler-level API evidence and model declarations. Express endpoints retain their HTTP method and path. Static guard evidence distinguishes a path-scoped middleware from a rate limiter or mounted router.
2. Anonymous Playwright discovery samples pages and links, including concrete dynamic URLs found in the app. It records redirects, live headings, exact selectors and match counts, text, form ownership, constraints and select options. The discovery browser blocks mutating request methods and service workers. Sampled pages can still depend on application data.
3. Feature discovery links route patterns to matching rendered pages. A control capability needs both handler evidence and a corresponding observed control. A link supplies a possible transition through its observed source, selector and destination. A sampled destination can add a heading. Handler, API and model links have different evidentiary strength. For example, a request from shared navigation can appear on several pages.
4. The project report exposes feature evidence, workflows, API method and path, constraints, data relationships, access policy observations, testing opportunities and unsampled areas. For ShopSphere it links the orders route to `OrdersPage`, `GET /api/orders`, `Order` and the source guard `ProtectedRoute`. This identifies where a future test belongs. It does not establish order ownership at runtime.
5. Local strategy ranks features against the requirement using words from feature names, routes, components and controls. It prioritizes matching controls and transitions and carries forward prerequisites, options, expected observable effects, gaps and source references. The existing token budget admits this compact context before lower-priority selector lists. Matching is deterministic and lexical.
6. The configured generation provider receives the requirement, selected strategy, bounded application evidence, target and executable schema. The revised prompt asks for distinct objectives, route-scoped controls, literal assertion operands, form ownership and outcomes after interaction. The Groq and Gemini paths remain available. Discovery, ranking, validation and code generation run locally. Each recorded benchmark generation used one Groq request. Gemini was covered by the local suite and was not called against ShopSphere in this investigation.
7. Local validation groups steps by case and checks route and selector evidence, operand consistency, duplicates, setup-only checks, placeholders, missing preconditions, dependencies and scope. It distinguishes a warning from a blocking defect. A literal href can be refined only when a unique observed link supports the step's stated intent. Redundant unconditional waits directly before retrying assertions in the same case are removed and recorded with their original step numbers. Remaining repeated fixed sleeps block approval. Complete explicitly grouped case-local numbering can be normalized. Ambiguous orders are rejected.
8. Structural errors can return HTTP 422. Repairable blocked plans remain available for review. Approval and execution check the saved assessment. Edits to generated steps recalculate quality against their analysis. Old plans without this metadata retain their existing execution path.
9. The existing Run Tests control, run endpoint, scenario isolation, Playwright template, selectors at execution, retries, cleanup and artifact generation remain the execution path. No executor or template file was edited. The worker aggregates observed results after execution.
10. The plan screen displays quality findings. The run screen and downloadable HTML/JSON reports distinguish assertions, setup, navigation, skipped work and execution errors. Planned links and live coverage are distinct. Whole-requirement, API and security coverage remain unknown when there is no denominator or direct verification.

## ShopSphere validation

The verification used the existing ShopSphere archive and the normal TestSphere upload, analyze, generate, approve and run workflows. The generated runs below started through the Run Tests button. The reviewed catalogue plan used the normal plan and run APIs. The target was the existing local ShopSphere instance. Its source, configuration and stored data were left untouched.

| Run | What the browser established |
|---|---|
| [Initial catalogue generation](../backend/artifacts/f374d5bb-81c6-4f49-bdbc-caaed7053d21/report.html) | Seven setup/action steps passed. Four assertions failed because descriptive text occupied the executable expectation field. This led to the operand check. A separate generation with ambiguous global numbering was rejected before execution. |
| [Initial guest cart](../backend/artifacts/fae44ec8-9c0f-44f6-81de-9620bef06aa1/report.html) | Three passed, one failed, one skipped. The sign-in copy matched. The unscoped link matched both the callout and navbar. This exposed an inventory truncation and scoping problem. |
| [Generated guest cart](../backend/artifacts/1a54777f-b54b-439f-9e26-fa4969d8bff1/report.html) | Nine of nine passed. One navigation, two clicks and six assertions. Verified the cart URL, visible callout, exact message, login URL, login form and sign-in text. The provider selected the scoped cart link itself. Six of six selector uses matched their established route. No fixed waits, duplicate scenarios, unknown routes or unsupported expected outcomes were flagged in the saved assessment. |
| [Generated search and sort](../backend/artifacts/3a14ea54-4cbb-43ce-8f18-daafaddf4690/report.html) | Six of seven passed. Selecting ascending price changed the URL as expected. Search typed in the catalogue but submitted the navbar. The first result was a monitor where the plan expected headphones. The empty-result objective was omitted. On replay with form ownership evidence, step 3 was blocked. A changed sort parameter alone does not verify numerical ordering. |
| [Generated partial and empty search](../backend/artifacts/6a57e891-60bc-4b93-9261-b6491ac4bfe2/report.html) | Nine of nine passed using a more specific requirement. Four assertions verified both query changes, a visible result and the actual empty-state text. Product identity remained unverified, and this provider response included two fixed waits. The final local normalization removed both waits when replayed against this response. |
| [Reviewed catalogue verification](../backend/artifacts/723728d7-1820-40a3-a9cd-2dedd1be2c0c/report.html) | Fourteen of fourteen passed, with zero fixed waits. The plan used the normalized search sequence. A reviewer strengthened the result check to require “AeroSound ANC Wireless Headphones”, added the Books filter and checked the selected monitor's name on its detail page. These additions were supplied during review. |

The guest-cart generation used 4,071 prompt tokens and 2,306 completion tokens. The generated search-and-sort run used 4,648 and 2,451. The more specific partial-and-empty-search run used 4,874 and 2,663. Each was a separate generation action. The original broader run and these focused runs cover different requirements, so their pass rates are unsuitable for measuring an overall improvement percentage.

The guest-cart plan linked three candidate features out of 59 inventory entries. Every case in that one-case plan had a functional assertion. The generated search-and-sort plan had two cases with assertions, zero wait-only or navigation-only cases, no exact duplicate cases, one ungrounded selector and one unsupported text expectation. Only one assertion passed in execution. A requirement text match is a candidate trace, not proof that every clause was tested.

One further single-call generation omitted the navigation destination and ended a no-match search with a sleep. The validator detected both defects and the approval endpoint returned HTTP 422. A reviewer supplied the observed route, product name check and empty-state assertion through the normal step-edit API. Run Tests then passed five of five, including both text assertions, with zero sleeps. [Final generated plan after review](../backend/artifacts/cfdfbb71-7a22-4972-8094-a4c9b3a3e95a/report.html)

### Domain coverage and outstanding verification

A separate reviewed guest suite passed 23 of 23 steps on the running application. It checked the actual client-side validation messages for empty registration and login forms, the guest wishlist message, sign-in redirects and notices for checkout, orders and admin, and increasing and decreasing a product's displayed quantity without adding it to the cart. [Guest forms, access and quantity run](../backend/artifacts/d3ee5d69-c04e-4525-8ab6-cfe0d1ffbfae/report.html)

| Domain | Verified or observed | Still open |
|---|---|---|
| Product discovery | Browse, partial query, matching product, no-result message, Books filter, sort parameter and a sampled product detail. | Numerical sort order across the result set and all category combinations. |
| Cart | Anonymous cart message, its sign-in transition and temporary product-detail quantity changes. | Add/remove, persisted quantities, price recalculation, truly empty authenticated cart and invalid quantities. |
| Authentication | Empty registration and login validation, guest sign-in destination, visible login page and redirects at sampled protected routes. | Successful login, account creation, invalid-credential behavior and logout. |
| Orders | Source route, endpoint, model and guard relationships. Guest access to checkout and order routes was sampled. | Checkout completion, order creation, history content and ownership guarantees. |
| Wishlist and reviews | Guest wishlist notice, controls and review section on a sampled product detail page. | Persistence, add/remove, review submission and rating validation. |
| Administration | Guest redirects at sampled admin routes and source guard evidence. | Distinguishing normal-user and admin permissions and verifying protected operations. |

Authenticated mutation checks need approved test accounts and disposable state. No such fixture was established during this verification. The static analyzer recognizes supported syntax patterns and samples a bounded number of pages. Dynamic composition, shared nav, inferred models and custom guards can introduce gaps or broad associations. A first visible result can pass during a transition. Meaningful business assertions still sometimes require a reviewer and a known data fixture.

## Security evidence and compatibility

Security review records observed middleware, possible ownership filters and HTTP observations with file or handler provenance. It defines an offline evidence interface for Semgrep, npm audit, pip-audit and passive ZAP records bound to an archive digest, target origin and profile. The run imported no external scanner findings. Runtime access enforcement and confirmed vulnerabilities remain unverified. A source guard or redirect supplies evidence for review without proving authorization correctness.

No database migration was required. Analysis uses the existing JSON field. Strategies, findings and audit records use existing plan metadata; verification counts use saved run artifacts. Existing routes remain in place. Generated plan responses expose additional execution metadata. Run detail exposes optional verification counters. The manual create-plan path also had an unrelated undefined generated-plan reference in the creation flow. Its correction was exercised by the fourteen-step reviewed catalogue run.

## File inventory

### Regression and artifact verification

The final backend suite passed **97 tests** with 73 warnings. It included the existing Playwright runner, plan generation, AI provider, project analysis and API regression tests. The Vite production build completed. Its largest minified JavaScript chunk was 535.36 kB, above the existing 500 kB warning threshold. The working diff passed the whitespace check.

The final analysis inspected 91 source files, 25 static routes, 20 sampled live pages, 32 UI components and 20 database models. It recorded 804 selector entries including 23 scoped-unique and 138 ambiguous entries. Of 63 endpoint records, seven were observed live, 13 were source-only and 43 carried access requirements. These counts combine static and runtime evidence and do not establish that 43 access policies were exercised. The open API-description route no longer inherits the unrelated login rate limiter as an authentication guard. The 59 feature entries include both route features and individual handler-backed controls. Forty-seven met the implementation's source-and-observation confirmation rules. Discovery recorded zero external AI calls and zero mutating requests.

The final analysis ID is `24b70cf2-492b-43d9-b7ab-eb3325433504`. The authenticated project download endpoints returned HTTP 200 for each format. Their locally saved counterparts are available as [HTML](../backend/artifacts/projects/5c135fc3-b4b7-4d7e-b01b-b0b0ded41072/analysis/24b70cf2-492b-43d9-b7ab-eb3325433504/project-analysis-report.html), [PDF](../backend/artifacts/projects/5c135fc3-b4b7-4d7e-b01b-b0b0ded41072/analysis/24b70cf2-492b-43d9-b7ab-eb3325433504/project-analysis-report.pdf) and [JSON](../backend/artifacts/projects/5c135fc3-b4b7-4d7e-b01b-b0b0ded41072/analysis/24b70cf2-492b-43d9-b7ab-eb3325433504/project-analysis-report.json). The archive and run reports live in the local TestSphere artifacts directory and are outside version control.

### Changed source and documentation

| File | Change |
|---|---|
| `backend/app/services/project_static_analyzer.py` | Nested route and guard extraction, control contracts, route-local handler and Prisma evidence, model constraints and provider. |
| `backend/app/services/project_live_explorer.py` | Read-only discovery controls, dynamic samples, form ownership, constraints and redirect handling. |
| `backend/app/services/project_analyzer.py` | Merge static/live evidence, preserve route-local control inventory, connect features and recommendations, attach review records. |
| `backend/app/services/feature_strategy.py` (new) | Discover route and control features and rank relevant test opportunities. |
| `backend/app/services/project_intelligence_context.py` | Budget and supply ranked application evidence to the provider. |
| `backend/app/services/ai_service.py` | Generation instructions, executable operand guidance and case-local order normalization. |
| `backend/app/services/plan_quality.py` (new) | Local plan assessment, conservative link grounding, wait normalization and execution metrics. |
| `backend/app/services/security_review.py` (new) | Scoped offline evidence and explicit verification limits. |
| `backend/app/services/project_analysis_report.py` | Render feature, workflow, business-data and policy evidence and testing opportunities. |
| `backend/app/api/test_plans.py` | Apply quality checks at generation, review and approval; correct manual creation. |
| `backend/app/api/test_runs.py` | Enforce saved gate and expose recorded verification counts. |
| `backend/app/schemas/__init__.py` | Add optional verification counters to run responses. |
| `backend/app/workers/tasks.py` | Aggregate verification after the existing executor returns results. |
| `backend/app/services/report_service.py` | Include verification counters in downloadable execution reports. |
| `frontend/src/pages/ProjectAnalysisReportPage.jsx` | Show feature evidence, opportunities and review limits. |
| `frontend/src/pages/PlanDetailPage.jsx` | Show quality assessment and findings during review. |
| `frontend/src/pages/RunDetailPage.jsx` | Show actual assertion, setup and navigation counts. |
| `backend/tests/test_feature_strategy_quality.py` (new) | Regression checks for feature discovery, scope, plan validation, form pairing, waits and security evidence. |
| `docs/phase1-intelligence-verification.md` (new) | Implementation record and links to the local verification artifacts. |

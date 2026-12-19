# Local security assessment in TestSphere

## Running it

Open a project and select **Security testing**. Choose the inspection categories and, optionally, an approved functional plan. Select **Approve and run selected checks**. Follow progress in the run view, expand a category, or filter findings by verification status. The final HTML and JSON reports include the same findings.

Re-run Project Intelligence for projects analyzed before this change to collect response and source evidence. The assessment itself reads the selected snapshot. A combined run also executes the functional plan against its configured target. Standalone completion describes successful processing of evidence. Individual findings describe what was observed.

## Coverage

| Category | Implemented | Remaining coverage |
|---|---|---|
| Security headers | Checks enforcing CSP script directives, framing controls, positive HTTPS HSTS max-age, nosniff, referrer policy, and presence of Permissions-Policy on sampled documents. | Fine-grained policy semantics, all browser variations and site-wide enforcement. |
| Session security | Checks HttpOnly, Secure on HTTPS, explicit SameSite, and the Secure requirement with SameSite=None for session-like cookies set by sampled documents. Only attributes are retained. | Cookies set only by API calls, authenticated flows, logout, session replay and access enforcement. |
| CORS | Identifies wildcard origins, broad methods or headers, and the credentialed-wildcard combination on captured document responses. | Origin reflection, route-specific API policies, preflight behavior and exploitability. |
| Information disclosure | Detects selected stack-trace, database-error and credential-shaped markers in bounded rendered text. Uploaded source is checked for selected credential markers. The report stores rule labels and source locations. | Comprehensive secret discovery, minified live assets and response bodies outside the sample. A marker alone does not establish credential validity. |
| HTTPS and TLS | Compares observed certificate dates with capture time, and flags absolute HTTP resource references on HTTPS pages. HTTP-only fixtures report TLS as untested. | Independent hostname verification, redirect chains, TLS versions, cipher analysis and causal proof of resource loading. |
| API behavior | Records methods and status codes from ordinary same-origin browser traffic. Server error statuses require investigation. | Cross-role behavior, unexpected method acceptance, response schemas and authorization enforcement. |
| SQL construction | Identifies selected dynamic database call patterns in uploaded source for local code review. | Data-flow analysis and runtime SQL injection verification. |
| HTML rendering | Identifies selected dynamic HTML sinks in uploaded source. | Input reflection tracking, stored injection, and executable XSS verification. |
| File access | Identifies selected source patterns where request parameters reach file APIs. | Runtime traversal and unauthorized file access verification. |
| Dependencies | Matches exact pins in requirements.txt and npm lockfiles with a packages map against explicit affected versions in a locally supplied advisory snapshot. | Range evaluation, other package ecosystems, full ecosystem coverage and automatic database updates. |

The engine uses five verification states. **NOT_VULNERABLE** applies only to the narrow condition recorded for a specific observation. **POTENTIAL** and **NEEDS_REVIEW** carry evidence and follow-up guidance. **NOT_TESTED** identifies missing evidence or unsupported techniques. The current rules do not demonstrate exploitability and therefore do not emit **CONFIRMED** vulnerabilities. An automated assessment cannot guarantee the absence of vulnerabilities.

## Implementation

- [Observation capture](../backend/app/security/observation.js) reads metadata from the existing Playwright analysis session. Document and final-page origins must match the configured origin. Query strings, cookie values, raw headers, and matched secret text are excluded from the security evidence. The ordinary application analysis phase still loads the application and its resources.
- [Source inspection](../backend/app/security/source.py) supplies bounded source indicators and pinned package records through the existing static analyzer. The engine does not execute uploaded code.
- [Assessment rules](../backend/app/security/engine.py) evaluate the selected categories locally, deduplicate findings, and summarize counts, severity, evidence, and limitations. The security path uses no LLM or external advisory service. No new runtime dependency was added.
- The existing run API verifies ownership, snapshot identity, project target and, when selected, the approved functional plan. A separate assessment record binds the evidence and chosen categories to a run. Celery and the existing local fallback run the checks. Redis/WebSocket events and persisted progress drive the run view.
- [Review and result controls](../frontend/src/components/SecurityAssessment.jsx) live in the project and run pages. The existing report service creates the combined HTML and JSON artifacts. Reports for functional-only runs retain their existing layout.
- Development creates the assessment table on startup. Existing production databases need [the SQL migration](../backend/migrations/002_security_assessments.sql). The worker and API must share the configured database and artifact directory.

### Optional offline advisory data

Set `SECURITY_ADVISORY_DB` on the worker to a local JSON file. The top-level object must contain an ISO UTC `generated_at` timestamp and an `advisories` array. Each entry uses OSV fields `id`, `affected[].package.ecosystem`, `affected[].package.name`, and `affected[].versions`. The matching rule ignores withdrawn entries. A missing, unreadable, empty, oversized or stale snapshot produces a coverage limitation. The freshness threshold is 30 days and the file limit is 16 MiB. Range-only advisories require separate review. No advisory data ships with TestSphere.

## Verification

- The full backend suite passed **132 tests, zero failures**. [The new tests](../backend/tests/test_security_baseline.py) exercise all ten categories, benign and warning-sign fixtures, scope and approval checks, stale advisory data, deduplication and reporting. An isolated SQLite fixture retained exactly the same schema and records across SQL and XSS source inspection with database connection creation and subprocess execution blocked.
- The frontend production build succeeded. Vite reported its bundle-size warning for the main JavaScript chunk.
- A local HTTP fixture supplied a normal document, one synthetic session cookie and a wildcard CORS header. A real Project Intelligence analysis captured the evidence. The standalone security run produced **zero additional HTTP requests** to the fixture. Neither Groq nor Google API credentials were supplied to the verification processes.
- In the combined run, a real Chromium browser opened the project, selected the approved functional plan, approved the security categories, and inspected filtered findings in the run page. An isolated Celery worker processed the run using Redis. The UI observed the security progress event; no browser page error was recorded. Both approved functional steps passed.
- The fixture produced **8 performed checks** and **15 untested conditions** across 10 categories. The performed checks consisted of 5 potential findings, 1 review finding and 2 narrow passes. Four missing document policies were rated low. The session-like cookie lacked HttpOnly and explicit SameSite and was rated medium. The wildcard CORS setting was informational pending an intended-client review. The engine reported **0 confirmed vulnerabilities**. The redacted session value was absent from the assessment.
- Verification used an isolated test application and a separate TestSphere database. ShopSphere was not used to manufacture findings. No active injection, executable XSS, traversal, authentication bypass or cross-origin probe was performed.

[Verified combined HTML report](../backend/artifacts/security-baseline-verification/f39ff2ae-cc4b-4c18-9f90-c784fccb69b3/report.html) · [Verified JSON findings](../backend/artifacts/security-baseline-verification/f39ff2ae-cc4b-4c18-9f90-c784fccb69b3/report.json)

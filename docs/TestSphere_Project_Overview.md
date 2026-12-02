# TestSphere: Executive Project Overview

**Platform Identity**: AI-Assisted Autonomous Web Testing and Self-Healing Platform  
**Target Repository**: `TestSphere`  
**Audit Date**: November 2026  
**Auditor**: Senior Software Architect & Technical Documentation Engineer  

---

## 1. Project Identity & Purpose
**TestSphere** is a modern end-to-end (E2E) testing platform that allows software engineers and QA teams to generate, manage, execute, and analyze automated browser test suites using natural-language requirements. It combines LLM-driven test planning, template-based Playwright test code synthesis, isolated runner execution, real-time WebSocket telemetry, and heuristic locator self-healing suggestions.

---

## 2. Actual Technology Stack

- **Frontend**:
  - React 19 (`19.2.8`) with Vite 8 (`8.2.0`)
  - React Router DOM v7 (`7.18.4`)
  - Lucide-React (`1.55.0`)
  - Custom responsive CSS design system (dark/light themes)
  - Native `fetch` + `XMLHttpRequest` API client with upload progress hooks
  - Native browser `WebSocket` client for live execution progress

- **Backend**:
  - Python 3.12 + FastAPI (`0.115.6`) + Uvicorn (`0.32.1`)
  - SQLAlchemy 2.0 (`2.0.36`) with asynchronous engine (`AsyncSession`)
  - SQLite via `aiosqlite` (default development mode) / PostgreSQL via `asyncpg` (production mode)
  - Pydantic v2 (`2.10.3`) and `pydantic-settings` (`2.6.1`)
  - Password hashing with Bcrypt (`passlib`) & JWT tokens (`python-jose`)
  - Celery (`5.4.0`) + Redis (`5.2.1`) with built-in multithreaded fallback when Redis is absent
  - Structured logging via `structlog` (`24.4.0`)

- **AI & Automation**:
  - Google Gemini (`gemini-2.0-flash`) via LangChain (`langchain-google-genai` `2.0.7`)
  - Heuristic & vector-based locator healing (`sentence-transformers` `all-MiniLM-L6-v2`)
  - Test runner: `@playwright/test` (`^1.62.0`) executed in Node.js subprocesses
  - Test code compilation: Jinja2 (`3.1.4`) template rendering (`playwright_test.js.j2`)
  - Report formats: HTML, JUnit XML (`junitparser`), JSON

---

## 3. Architecture Summary

TestSphere uses a decoupled, event-driven control plane:

1. **Client Tier**: React SPA handling authentication, project onboarding, interactive test plan authoring, and real-time execution monitoring.
2. **API Control Plane**: FastAPI REST gateway enforcing JWT auth, SSRF-safe URL validation, secure ZIP archive extraction, and WebSocket connection pooling.
3. **Task & Execution Plane**:
   - Dispatches test runs through Celery if Redis is configured, or transparently falls back to an in-process thread runner.
   - Generates sandboxed Playwright test files in temporary directories using Jinja2 templates.
   - Executes headless Chromium via Node.js CLI, capturing JSON results, screenshots, console logs, and network failures.
4. **Telemetry & Event Bus**:
   - Emits step progress events via Redis Pub/Sub if available.
   - Falls back to database polling over WebSocket if Redis is absent.
5. **Data & Storage Tier**: Relational persistence via SQLAlchemy; file artifacts (screenshots, reports) saved to structured filesystem directories.

---

## 4. Feature Implementation Matrix

| Subsystem | Implemented Features | Incomplete / Pending Features |
|---|---|---|
| **Authentication** | Registration, Login, JWT verification, Current User endpoint (`/api/auth/me`), React AuthContext. | Password reset, email verification, role-based access control (RBAC). |
| **Projects** | Project creation (URL, Local URL, ZIP upload), listing, search, updating, deletion, dashboard metrics aggregation. | Automated Docker container spin-up for uploaded ZIP source code. |
| **File Ingestion** | Size limits (100 MB), safe zip extraction, path traversal prevention, extension whitelisting, framework detection (React, Next, Vue, etc.). | Building and running containerized apps directly from uploaded source code. |
| **URL Security** | Protocol whitelist (http/https), cloud metadata IP blocking (`169.254.169.254`), private IP protection, DNS resolution checks. | Egress proxy tunneling for corporate intranet testing. |
| **AI Test Planning** | Natural-language prompt parsing, Pydantic structured output, Gemini API integration, deterministic 3-step smoke test fallback. | Interactive multi-turn test plan refinement dialog. |
| **Code Generation** | Jinja2 template rendering supporting 12 Playwright actions (navigate, click, fill, assert_text, assert_visible, screenshot, etc.). | Generation of TypeScript definitions or multi-page shared fixture suites. |
| **Browser Execution** | Sandboxed subprocess execution, Chromium browser detection, JSON reporter extraction, screenshot capture. | Requires `npm install` in `backend` to run locally; per-run Docker container sandboxing is planned. |
| **Result Mapping** | ANSI sequence stripping, step result extraction, failure classification (Locator, Assertion, Network, Timeout, App Error). | Video capture and Playwright trace recording are currently disabled in test configuration. |
| **Telemetry** | WebSocket streaming, Redis pub/sub broadcasting, database-polling fallback. | Historical trend charts (run duration trends over time). |
| **Self-Healing** | 4 regex heuristic strategies (role/name, labels, visible text, data-testid) + semantic vector similarity using sentence-transformers. | Dynamic live replay loop (re-running the step with healed selector during the same test run). |
| **Artifacts** | HTML, JUnit XML, and JSON report generation, secure path-verified file downloads. | Cloud object storage (AWS S3, Google Cloud Storage) integration. |

---

## 5. Database Schema Summary

The database is defined using SQLAlchemy 2.0 declarative models:

1. **`users`**: User accounts (UUID, email, username, hashed_password, is_active, timestamps).
2. **`projects`**: Test projects (UUID, owner_id, name, type [url, local_url, zip_upload], target_url, upload_id, framework, env_vars).
3. **`uploads`**: Uploaded archives (UUID, owner_id, filename, stored_path, content_hash, framework, scripts, validation_status).
4. **`test_plans`**: Test plans (UUID, project_id, name, requirements, status, ai_assumptions, ai_warnings, version).
5. **`test_steps_plan`**: Ordered test steps (UUID, plan_id, order, title, action_type, selector, value, assertion, timeout_ms).
6. **`generated_tests`**: Synthesized Playwright JS files (UUID, plan_id, filename, content, version).
7. **`test_runs`**: Execution runs (UUID, project_id, test_plan_id, status, browser, step counts, duration_ms, error_message).
8. **`step_results`**: Individual step outcomes (UUID, run_id, order, title, status, failure_kind, error_message, logs, ai_explanation).
9. **`heal_attempts`**: Locator healing records (UUID, step_result_id, original_selector, proposed_selector, strategy, confidence, heal_status).
10. **`artifacts`**: Run artifacts (UUID, run_id, step_result_id, kind [screenshot, report_html, report_junit, report_json], stored_path, mime_type).

---

## 6. API Summary

- **Authentication**: `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me`
- **Projects**: `GET /api/projects/dashboard`, `GET /api/projects`, `POST /api/projects`, `GET /api/projects/{id}`, `PATCH /api/projects/{id}`, `DELETE /api/projects/{id}`
- **Test Plans**: `GET /api/test-plans/project/{id}`, `POST /api/test-plans`, `POST /api/test-plans/generate`, `GET /api/test-plans/{id}`
- **Test Runs**: `GET /api/test-runs/project/{id}`, `POST /api/test-runs`, `GET /api/test-runs/{id}`, `POST /api/test-runs/{id}/cancel`
- **Uploads**: `POST /api/uploads`, `GET /api/uploads/{id}`
- **Artifacts**: `GET /api/artifacts/run/{run_id}`, `GET /api/artifacts/{id}`, `GET /api/artifacts/{id}/download`
- **WebSockets**: `WS /ws/run/{run_id}?token=...`

---

## 7. Testing & Verification Summary

- **Pytest Suite Verification**: 19 automated tests exist across 3 test files.
- **Passing Tests (14 passed)**: Comprehensive verification of result mapping logic (`result_mapper.py`), failure classification, ANSI stripping, step ordering, partial failure states, and browser binary detection.
- **Failing Tests (5 failed)**: Integration tests relying on the Playwright CLI failed because `npm install` has not been run in `backend/` to install `@playwright/test`.
- **Collection Error (1 error)**: `test_api_regressions.py` failed during collection due to missing `email-validator` in the Python virtual environment.

---

## 8. Important Source File Locations

```text
TestSphere/
├── backend/
│   ├── app/
│   │   ├── api/                   # REST and WebSocket endpoints
│   │   │   ├── artifacts.py       # Artifact downloads & path validation
│   │   │   ├── auth.py            # User registration & login routes
│   │   │   ├── projects.py        # Project CRUD & dashboard statistics
│   │   │   ├── test_plans.py      # Test plan authoring & AI generation
│   │   │   ├── test_runs.py       # Run dispatching & cancellation
│   │   │   ├── uploads.py         # ZIP archive upload & inspection
│   │   │   └── ws.py              # WebSocket telemetry streaming
│   │   ├── models/
│   │   │   └── __init__.py        # 10 SQLAlchemy ORM database models
│   │   ├── schemas/
│   │   │   └── __init__.py        # Pydantic request/response models
│   │   ├── services/
│   │   │   ├── ai_service.py      # Gemini LLM prompts, LangChain & demo fallback
│   │   │   ├── report_service.py  # HTML, JUnit XML, and JSON report generator
│   │   │   ├── result_mapper.py   # Playwright JSON output parser & classifier
│   │   │   ├── self_heal_service.py # DOM heuristics & sentence-transformer embeddings
│   │   │   ├── test_generator.py  # Playwright test code generator
│   │   │   ├── upload_service.py  # Secure zip extraction & framework detector
│   │   │   └── url_validator.py   # SSRF defense & hostname resolution
│   │   ├── templates/
│   │   │   └── playwright_test.js.j2 # Jinja2 Playwright test template
│   │   ├── workers/
│   │   │   ├── celery_app.py      # Celery application configuration
│   │   │   └── tasks.py           # Background test runner execution task
│   │   ├── config.py              # Environment configuration & settings
│   │   ├── database.py            # Async database engine & session maker
│   │   └── main.py                # FastAPI entry point & CORS configuration
│   ├── tests/                     # Pytest regression suite
│   │   ├── test_api_regressions.py
│   │   ├── test_playwright_runner.py
│   │   └── test_step_result_mapping.py
│   ├── package.json               # Playwright runner npm dependencies
│   └── requirements.txt           # Python backend dependencies
├── frontend/
│   ├── src/
│   │   ├── api/
│   │   │   └── client.js          # Fetch client, JWT interceptor & upload progress
│   │   ├── components/
│   │   │   ├── Sidebar.jsx        # Navigation sidebar with responsive toggle
│   │   │   └── ui.jsx             # Reusable UI component library
│   │   ├── pages/
│   │   │   ├── DashboardPage.jsx  # Metrics cards & recent test runs
│   │   │   ├── LandingPage.jsx    # Hero landing page
│   │   │   ├── LoginPage.jsx      # Login form
│   │   │   ├── NewPlanPage.jsx    # AI test plan generator form
│   │   │   ├── NewProjectPage.jsx # Project onboarding form (URL / ZIP)
│   │   │   ├── PlanDetailPage.jsx # Interactive test plan editor
│   │   │   ├── ProjectDetailPage.jsx # Project summary & plan listing
│   │   │   ├── ProjectsPage.jsx   # Project catalog with search
│   │   │   ├── RecentRunsPage.jsx # Test run history table
│   │   │   ├── RegisterPage.jsx   # Account registration form
│   │   │   ├── RunDetailPage.jsx  # Live WebSocket execution viewer & diagnostics
│   │   │   └── SettingsPage.jsx   # Configuration & environment status
│   │   ├── App.jsx                # Router configuration & protected routes
│   │   ├── AuthContext.jsx        # User authentication state provider
│   │   └── index.css              # Design system tokens and styles
│   ├── package.json               # Frontend dependencies (React 19, Vite 8)
│   └── vite.config.js             # Vite bundler configuration
├── docker-compose.yml             # Postgres & Redis container definitions
├── .env.example                   # Environment configuration template
├── TestSphere_Technical_Audit.md  # Formal technical audit report
└── TestSphere_Project_Overview.md # Executive overview document
```

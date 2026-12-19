<div align="center">

# 🧪 TestSphere

### AI-Powered Web Application Intelligence & Automated Testing Platform

**Analyze applications. Generate intelligent test plans. Automate browser testing. Discover potential issues.**

Transform source code, live websites and natural-language requirements into structured, executable and evidence-backed testing workflows.

<br/>

![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-20232A?style=for-the-badge&logo=react&logoColor=61DAFB)
![Playwright](https://img.shields.io/badge/Playwright-2EAD33?style=for-the-badge&logo=playwright&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-316192?style=for-the-badge&logo=postgresql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-DC382D?style=for-the-badge&logo=redis&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)

<br/>

![Status](https://img.shields.io/badge/Status-Active%20Development-success)
![AI](https://img.shields.io/badge/AI-Enabled-blueviolet)
![Automation](https://img.shields.io/badge/Automation-Playwright-green)
![Platform](https://img.shields.io/badge/Platform-Web-blue)

<br/>

[Overview](#-overview) •
[Features](#-key-features) •
[Architecture](#-system-architecture) •
[Installation](#-getting-started) •
[Benchmarks](#-ai-benchmarking) •
[Roadmap](#-development-roadmap)

</div>

---

## 📌 Table of Contents

- [Overview](#-overview)
- [Problem Statement](#-problem-statement)
- [Our Solution](#-our-solution)
- [Key Features](#-key-features)
- [Project Intelligence Engine](#-project-intelligence-engine)
- [AI-Powered Test Planning](#-ai-powered-test-planning)
- [Autonomous Test Planning](#-autonomous-test-planning)
- [Security Assessment](#-security-assessment)
- [System Architecture](#-system-architecture)
- [Testing Workflow](#-testing-workflow)
- [Technology Stack](#-technology-stack)
- [Project Structure](#-project-structure)
- [Getting Started](#-getting-started)
- [Environment Configuration](#-environment-configuration)
- [Example Use Case](#-example-use-case)
- [API Documentation](#-api-documentation)
- [AI Benchmarking](#-ai-benchmarking)
- [Security and Privacy](#-security-and-privacy)
- [Current Limitations](#-current-limitations)
- [Development Roadmap](#-development-roadmap)
- [Contributing](#-contributing)
- [Author](#-author)
- [License](#-license)

---

## 🚀 Overview

**TestSphere** is an AI-powered web application intelligence and automated testing platform designed to simplify the software testing lifecycle through artificial intelligence, static code analysis, browser automation and evidence-based test generation.

TestSphere allows developers, QA engineers and software teams to analyze applications, generate structured test plans, execute automated browser tests and investigate testing failures through a unified platform.

The platform combines source code understanding with live browser exploration to provide application-specific context for AI-generated tests.

Users can provide:

- A running web application URL
- A source code ZIP archive
- Both source code and a running application
- Natural-language testing requirements

TestSphere processes the available information to understand the application's structure, identify functionality, discover interactive elements and generate executable testing workflows.

### 🎯 Project Vision

To build an intelligent software testing platform capable of understanding web applications, identifying testing opportunities, generating reliable test scenarios and reducing the manual effort required for software quality assurance.

### Project Information

| Attribute | Details |
|---|---|
| Project Name | TestSphere |
| Domain | Artificial Intelligence and Software Testing |
| Application Type | Full-Stack Web Application |
| Architecture | Modular Client-Server Architecture |
| AI Integration | Groq and Google Gemini |
| Browser Automation | Playwright |
| Backend | FastAPI |
| Frontend | React + Vite |
| Database | SQLite / PostgreSQL |
| Background Processing | Celery + Redis / Local Background Execution |
| Development Status | Active Development |

---

## ❗ Problem Statement

Software testing remains one of the most resource-intensive stages of the software development lifecycle.

Traditional testing approaches frequently require extensive manual effort, specialised automation knowledge and continuous maintenance.

### 1. Manual Test Planning

Developers and QA engineers must manually understand application functionality, identify testing scenarios and prepare detailed test cases.

### 2. Automation Complexity

Writing and maintaining browser automation scripts requires knowledge of testing frameworks, selectors, synchronization and application behaviour.

### 3. Limited Application Understanding

Generic AI-generated test cases can contain incorrect selectors, nonexistent routes and unsupported assumptions about application behaviour.

### 4. Frequent UI Changes

Changes in application structure, element identifiers and page layouts can break existing automation scripts.

### 5. Fragmented Testing Tools

Functional testing, application analysis, security assessment, execution monitoring and reporting often require separate tools.

### 6. Difficult Failure Analysis

Identifying whether a test failed because of an application defect, incorrect selector, network issue or generated test error can require significant investigation.

---

## 💡 Our Solution

TestSphere brings application analysis, intelligent test generation, browser automation and reporting into a single testing platform.

The system extracts relevant information from the target application before generating test scenarios.

This helps provide AI models with application-specific evidence and reduces reliance on unsupported assumptions.

```mermaid
flowchart LR
    A[Application Input] --> B[Application Analysis]
    B --> C[AI Test Planning]
    C --> D[Automated Execution]
    D --> E[Results and Reports]
```

### Core Objectives

- Reduce manual test preparation.
- Improve the relevance of generated test cases.
- Provide application-aware AI test generation.
- Simplify browser automation.
- Identify unsupported testing assumptions.
- Improve testing visibility and traceability.
- Support evidence-based security assessment.
- Establish measurable AI evaluation infrastructure.

---

## ✨ Key Features

### 🧠 1. Project Intelligence Engine

Automatically extracts and organizes structural information from the target application.

- Source code analysis
- Application route discovery
- Component hierarchy analysis
- API endpoint identification
- Database model discovery
- Feature identification
- UI element inventory
- Source-to-browser relationship mapping
- Application intelligence reports

### 🤖 2. AI-Powered Test Generation

Converts natural-language testing requirements into structured test plans.

- Context-aware test generation
- Positive and negative test scenarios
- Structured AI responses
- Application-specific test steps
- Expected outcome generation
- Assertion generation
- Priority classification
- Test case validation

### 🌐 3. Live Browser Exploration

Uses Playwright to inspect running applications and collect browser evidence.

- DOM inspection
- Interactive element discovery
- Form identification
- Button and input detection
- Link and route exploration
- Accessible element information
- Selector identification
- Observed browser requests

### 🔍 4. Intelligent Context Selection

Selects relevant application information before sending requests to the configured AI provider.

- Requirement-based relevance scoring
- Relevant route selection
- Feature matching
- Selector prioritisation
- Context deduplication
- Prompt token budgeting
- Application evidence filtering

### ⚙️ 5. Automated Browser Testing

Generates and executes Playwright automation scripts from approved test plans.

Supported operations include:

- Page navigation
- Button clicks
- Input field interactions
- Dropdown selection
- Checkbox operations
- Element visibility assertions
- Text assertions
- URL assertions
- Screenshots
- Conditional waiting

### ✅ 6. Test Plan Quality Validation

Evaluates generated test plans before execution.

- Duplicate test case detection
- Missing assertion detection
- Unverified selector identification
- Invalid navigation detection
- Incorrect form submission detection
- Unsupported verification detection
- Missing precondition warnings
- Test case consistency checks

### ⚡ 7. Background Test Execution

Supports asynchronous test execution through multiple execution modes.

- Celery worker integration
- Redis-backed task processing
- Local background execution
- Execution timeout management
- Step-level progress tracking
- Test cancellation
- Failure tracking
- Execution dependency handling

### 📊 8. Detailed Test Reporting

Provides structured reports to help users understand testing outcomes.

- Passed and failed tests
- Skipped execution steps
- Step-level results
- Execution duration
- Error messages
- Failure classification
- Screenshots and available artifacts
- HTML reports
- JSON reports
- Project analysis history

### 🔐 9. Authentication and Project Management

- User registration
- JWT-based authentication
- Password hashing
- Project ownership checks
- Project management
- Test plan management
- Execution history
- Artifact management

### 🎨 10. Interactive Testing Dashboard

A React-based interface for managing the complete testing workflow.

- Project overview
- Testing dashboards
- Application intelligence reports
- Test plan review
- Execution monitoring
- Test result visualization
- Artifact downloads
- Testing history

---

## 🧠 Project Intelligence Engine

The Project Intelligence Engine is one of the central components of TestSphere.

It creates a structured representation of the target application using available source code and live browser evidence.

The analysis stage operates locally without requiring external AI API calls.

```mermaid
flowchart TD
    A[Source Code ZIP] --> C[Static Analysis Engine]
    B[Running Application URL] --> D[Live Browser Explorer]

    C --> E[Routes and Components]
    C --> F[API and Database Models]

    D --> G[DOM and UI Elements]
    D --> H[Observed Navigation]

    E --> I[Application Evidence Mapping]
    F --> I
    G --> I
    H --> I

    I --> J[Project Intelligence Report]
    J --> K[AI Test Planning]
```

### Static Source Code Analysis

The static analyzer examines supported source files to identify application structure and relationships.

| Analysis Category | Information Extracted |
|---|---|
| Framework Detection | Recognised application technologies |
| Route Analysis | Application routes and page structure |
| Component Analysis | Components and relationships |
| API Analysis | Endpoint paths and HTTP methods |
| Database Analysis | Recognised models and relationships |
| Feature Analysis | Potential application functionality |
| Selector Analysis | Source-level UI identifiers |

### Live Application Analysis

The browser exploration engine collects evidence from reachable application pages.

| Analysis Category | Information Extracted |
|---|---|
| DOM Inspection | Visible and interactive elements |
| Form Analysis | Input fields and submission controls |
| Navigation | Discovered links and destinations |
| Selector Analysis | Element identification strategies |
| Network Observation | Observed endpoint requests |
| Accessibility Information | Roles and accessible names |

### Source Code and Browser Matching

When both source code and a running URL are provided, TestSphere compares available evidence to determine whether they represent the same application.

The matching process considers:

- Route similarities
- UI element identifiers
- Application structure
- Source-to-DOM relationships
- Recognised application features

This helps identify potential mismatches before generating test plans.

### Supported Project Input Modes

| Input Mode | Static Analysis | Live Analysis | Browser Execution |
|---|:---:|:---:|:---:|
| URL Only | ❌ | ✅ | ✅ |
| ZIP Only | ✅ | ❌ | Requires running URL |
| ZIP + URL | ✅ | ✅ | ✅ |

> Static analysis identifies potential functionality. Live browser evidence helps establish which functionality is actually observable.

---

## 🤖 AI-Powered Test Planning

TestSphere integrates language models with application-specific context to generate structured and executable test plans.

### Supported AI Providers

| Provider | Integration | Status |
|---|---|---|
| Groq | OpenAI-compatible API | Primary |
| Google Gemini | Google Generative AI SDK | Supported |

The application uses direct provider integrations and custom Python orchestration.

### AI Planning Pipeline

```mermaid
flowchart TD
    A[User Requirements] --> B[Requirement Processing]
    C[Project Intelligence] --> D[Context Selection]
    E[Live DOM Evidence] --> D

    B --> F[Prompt Assembly]
    D --> F

    F --> G[Token Budget Management]
    G --> H[AI Provider]
    H --> I[Structured Response]

    I --> J[Schema Validation]
    J --> K[Selector Verification]
    K --> L[Test Quality Assessment]
    L --> M[Human Review]
    M --> N[Approved Test Plan]
```

### Context-Aware Generation

Before generating test cases, the system selects relevant application evidence such as:

- Available application routes
- Relevant application features
- High-confidence selectors
- Component relationships
- Available form controls
- Observed API endpoints
- Authentication requirements
- Known application uncertainties

### Token Budget Management

Large application inventories can exceed model context limits and increase inference costs.

TestSphere implements:

- Relevance-based context selection
- Estimated token counting
- Context prioritisation
- Duplicate information removal
- Bounded prompt construction
- Configurable generation settings

### Example AI-Generated Test Case

The following is an illustrative representation of a generated test case.

```json
{
  "id": "TC-001",
  "name": "Verify invalid login credentials",
  "priority": "high",
  "test_type": "negative",
  "steps": [
    {
      "order": 1,
      "action_type": "navigate",
      "value": "http://localhost:3000/login"
    },
    {
      "order": 2,
      "action_type": "fill",
      "selector": "#email",
      "value": "test@example.com"
    },
    {
      "order": 3,
      "action_type": "fill",
      "selector": "#password",
      "value": "invalid-password"
    },
    {
      "order": 4,
      "action_type": "click",
      "selector": "#login-button"
    },
    {
      "order": 5,
      "action_type": "assert_visible",
      "selector": "#error-message"
    }
  ],
  "expected_result": "An authentication error is displayed."
}
```

---

## 🧩 Autonomous Test Planning

> **Development Feature:** Available in the local development implementation. Check for `backend/app/api/autonomous.py` in your checkout.

Autonomous Test Planning allows TestSphere to identify potential testing scenarios directly from application intelligence, with optional user-provided requirements.

The system uses collected application evidence to propose testing strategies and executable scenarios.

### Capabilities

- Automatic testing opportunity identification
- Application feature classification
- Evidence-backed test case generation
- Structured testing strategies
- Individual test case review
- Editable test scenarios
- Local validation
- Category-based approval
- Approved execution snapshots

### Autonomous Planning Workflow

```mermaid
flowchart TD
    A[Project Intelligence] --> B[Application Evidence Catalog]
    B --> C[AI Strategy Generation]
    C --> D[Generated Test Scenarios]
    D --> E[Local Validation]

    E --> F{Review Decision}

    F -->|Approve| G[Approved Test Plan]
    F -->|Modify| H[Edit Test Cases]
    F -->|Reject| I[Excluded Scenarios]

    H --> E
    G --> J[Playwright Execution]
    J --> K[Execution Report]
```

Human approval remains part of the execution workflow.

Rejected and unapproved scenarios remain untested.

---

## 🛡️ Security Assessment

> **Development Feature:** Available in the local development implementation. Check for `backend/app/security/engine.py` in your checkout.

TestSphere includes an evidence-based security assessment module for examining selected application security configurations.

The module evaluates information collected during application analysis and presents findings through structured reports.

### Assessment Categories

| Category | Assessment Scope |
|---|---|
| Security Headers | Selected HTTP security configuration indicators |
| Content Security Policy | Observed CSP configuration |
| Session Security | Selected cookie security attributes |
| CORS Configuration | Observed cross-origin policy indicators |
| Information Disclosure | Selected sensitive information indicators |
| Source Code Review | Selected configuration and credential indicators |

### Security Assessment Features

- Category-based assessment selection
- Evidence-based findings
- Verification status tracking
- Structured security reports
- Standalone security assessment
- Combined functional and security reporting

### Assessment Workflow

```mermaid
flowchart TD
    A[Application Evidence] --> B[Security Assessment Engine]
    B --> C[Configuration Review]
    B --> D[Source Evidence Review]
    B --> E[Browser Evidence Review]

    C --> F[Finding Classification]
    D --> F
    E --> F

    F --> G[Security Assessment Report]
```

> Security assessment results describe the evidence available to TestSphere. They do not establish comprehensive security coverage or replace a professional security audit.

---

## 🏗️ System Architecture

TestSphere follows a modular architecture separating the frontend, backend, application analysis, AI generation, browser execution and persistent storage.

```mermaid
flowchart TD
    A[User] --> B[React Frontend]
    B --> C[FastAPI Backend]

    C --> D[Authentication Service]
    C --> E[Project Management]
    C --> F[Project Intelligence Engine]

    F --> G[Static Source Analyzer]
    F --> H[Live Browser Explorer]

    G --> I[Application Evidence]
    H --> I

    I --> J[AI Context Selection]
    J --> K[Groq or Gemini]

    K --> L[Test Plan Validation]
    L --> M[User Review and Approval]

    M --> N[Execution Dispatcher]

    N --> O[Local Background Runner]
    N --> P[Celery and Redis]

    O --> Q[Playwright Execution]
    P --> Q

    Q --> R[Result Processing]
    R --> S[Reports and Artifacts]

    C <--> T[(SQLite or PostgreSQL)]
    S --> B
```

### Architectural Components

| Component | Responsibility |
|---|---|
| Frontend | User interaction and visualization |
| API Layer | Request handling and application services |
| Authentication Service | User authentication and access management |
| Project Analyzer | Static and live application analysis |
| Intelligence Engine | Application evidence processing |
| AI Service | Structured test generation |
| Context Selector | Relevant evidence selection |
| Quality Validator | Generated plan reliability checks |
| Test Generator | Playwright script generation |
| Execution Worker | Background test execution |
| Result Mapper | Step-level execution result processing |
| Report Service | Test reports and artifacts |
| Database | Persistent application storage |

### Execution Modes

#### Local Execution

Suitable for development and lightweight deployments.

- SQLite database
- Local background threads
- Local Playwright execution
- No mandatory Redis server

#### Distributed Worker Execution

Supports separate background task processing.

- Celery workers
- Redis message broker
- Configurable database
- Background execution management

The application can fall back to local background execution when an active Celery worker is unavailable.

---

## 🔄 Testing Workflow

### Step 1 — Create a Project

Provide a running application URL, upload a source code ZIP archive or supply both.

### Step 2 — Analyze the Application

TestSphere examines available source code and browser evidence to generate a Project Intelligence report.

### Step 3 — Define Testing Requirements

Provide natural-language requirements or use the autonomous planning workflow when available.

### Step 4 — Generate Test Cases

The AI service generates structured testing scenarios using relevant application context.

### Step 5 — Validate and Review

Review generated steps, selectors, expected outcomes and quality warnings.

### Step 6 — Approve the Test Plan

Approve the test cases that should be executed.

### Step 7 — Generate Automation Scripts

The backend converts approved steps into Playwright automation code.

### Step 8 — Execute Tests

The execution engine launches the configured browser and performs the approved actions.

### Step 9 — Analyze Results

Review execution outcomes, error messages, skipped steps and available artifacts.

### Step 10 — Export Reports

Download structured reports for documentation, debugging and further analysis.

---

## 🛠️ Technology Stack

### Frontend

| Technology | Purpose |
|---|---|
| React | Component-based user interface |
| Vite | Development server and build tooling |
| React Router | Client-side routing |
| JavaScript | Application logic |
| CSS | Styling and responsive layouts |
| GSAP | Interface animations |
| Lucide React | Icon library |

### Backend

| Technology | Purpose |
|---|---|
| Python | Core application logic |
| FastAPI | REST API development |
| Pydantic | Request and response validation |
| SQLAlchemy | Database ORM |
| Uvicorn | ASGI application server |
| JWT | Authentication |
| Passlib | Password hashing |
| HTTPX | Asynchronous HTTP communication |
| Jinja2 | Automation script generation |
| Structlog | Structured application logging |

### Artificial Intelligence

| Technology | Purpose |
|---|---|
| Groq API | Primary language model integration |
| Google Gemini | Alternative language model integration |
| Structured JSON Generation | Predictable AI output |
| Custom Context Selection | Application-specific evidence retrieval |
| Deterministic Validation | Generated test quality assessment |

### Browser Automation

| Technology | Purpose |
|---|---|
| Playwright Python | Browser inspection and exploration |
| Playwright Test | Generated browser test execution |
| Chromium | Default browser environment |
| Node.js | Automation script runtime |

### Database and Infrastructure

| Technology | Purpose |
|---|---|
| SQLite | Default local database |
| PostgreSQL | Configurable relational database |
| Redis | Message broker and task results |
| Celery | Background task processing |
| Docker | Containerized infrastructure |
| Docker Compose | Multi-service configuration |

### Testing and Evaluation

| Technology | Purpose |
|---|---|
| Pytest | Backend testing |
| Pytest Asyncio | Asynchronous testing |
| HTTPX | API testing |
| Playwright | Browser regression testing |
| Custom Benchmark Harness | Retrieval and execution evaluation |

---

## 📁 Project Structure

The following structure represents the expanded development architecture.

```text
TestSphere/
│
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── auth.py
│   │   │   ├── projects.py
│   │   │   ├── project_analysis.py
│   │   │   ├── autonomous.py
│   │   │   ├── test_plans.py
│   │   │   ├── test_runs.py
│   │   │   ├── artifacts.py
│   │   │   ├── uploads.py
│   │   │   └── ws.py
│   │   │
│   │   ├── models/
│   │   ├── schemas/
│   │   │
│   │   ├── services/
│   │   │   ├── ai_service.py
│   │   │   ├── project_analyzer.py
│   │   │   ├── project_static_analyzer.py
│   │   │   ├── project_live_explorer.py
│   │   │   ├── project_matcher.py
│   │   │   ├── project_intelligence_context.py
│   │   │   ├── project_analysis_report.py
│   │   │   ├── feature_strategy.py
│   │   │   ├── plan_quality.py
│   │   │   ├── autonomous_validation.py
│   │   │   ├── strategy_report.py
│   │   │   ├── test_generator.py
│   │   │   ├── result_mapper.py
│   │   │   ├── report_service.py
│   │   │   ├── self_heal_service.py
│   │   │   └── url_validator.py
│   │   │
│   │   ├── security/
│   │   ├── templates/
│   │   ├── workers/
│   │   ├── auth.py
│   │   ├── config.py
│   │   ├── database.py
│   │   └── main.py
│   │
│   ├── benchmarks/
│   ├── migrations/
│   ├── tests/
│   ├── requirements.txt
│   ├── package.json
│   └── .env.example
│
├── frontend/
│   ├── src/
│   │   ├── api/
│   │   ├── components/
│   │   └── pages/
│   ├── package.json
│   └── vite.config.js
│
├── docs/
├── docker-compose.yml
├── start.bat
├── .env.example
├── .gitignore
└── README.md
```

### Directory Responsibilities

| Directory | Responsibility |
|---|---|
| `backend/app/api` | REST API endpoints |
| `backend/app/models` | Database models |
| `backend/app/schemas` | Data validation schemas |
| `backend/app/services` | Core business and AI logic |
| `backend/app/security` | Security assessment module |
| `backend/app/templates` | Playwright script templates |
| `backend/app/workers` | Background execution |
| `backend/benchmarks` | AI evaluation framework |
| `backend/tests` | Automated backend tests |
| `frontend/src` | React application |
| `docs` | Technical documentation |

> Some directories belong to the development implementation and may be absent from earlier repository snapshots.

---

## 🚀 Getting Started

### Prerequisites

Install the following software before running TestSphere.

| Requirement | Recommended Version |
|---|---|
| Python | 3.12 |
| Node.js | 22.12+ |
| npm | Compatible with installed Node.js |
| Git | Recent stable version |
| Chromium | Installed through Playwright |

Optional infrastructure:

- PostgreSQL
- Redis
- Docker
- Docker Compose

### 1. Clone the Repository

```bash
git clone https://github.com/Shrijeshkc2006/TestSphere.git
cd TestSphere
```

### 2. Set Up the Backend

Navigate to the backend directory.

```bash
cd backend
```

Create a Python virtual environment.

```bash
python -m venv venv
```

Activate the virtual environment.

#### Windows PowerShell

```powershell
.\venv\Scripts\Activate.ps1
```

#### Linux / macOS

```bash
source venv/bin/activate
```

Install Python dependencies.

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt "bcrypt==4.0.1"
```

### 3. Install Playwright Dependencies

Install Chromium for the Python browser inspection tools.

```bash
python -m playwright install chromium
```

Install the Node.js automation dependencies.

```bash
npm ci
npx playwright install chromium
```

Both installations are required because Python-based browser inspection and Node.js-based test execution can use different Playwright browser builds.

### 4. Configure Environment Variables

Create a backend environment file from the example.

#### Windows PowerShell

```powershell
Copy-Item .env.example .env
```

#### Linux / macOS

```bash
cp .env.example .env
```

Edit `.env` and configure the required credentials.

### 5. Start the Backend Server

```bash
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The backend should now be available at:

```text
http://localhost:8000
```

### 6. Set Up the Frontend

Open another terminal from the repository root.

```bash
cd frontend
npm ci
npm run dev
```

Open the application using the URL displayed by Vite.

```text
http://localhost:5173
```

### 7. Verify the Installation

| Service | URL |
|---|---|
| Frontend | http://localhost:5173 |
| Backend | http://localhost:8000 |
| Health Check | http://localhost:8000/api/health |
| Swagger UI | http://localhost:8000/api/docs |
| ReDoc | http://localhost:8000/api/redoc |

---

## ⚡ One-Click Startup for Windows

TestSphere includes a Windows startup script for convenient local development.

After completing the initial dependency installation and configuration, run:

```powershell
.\start.bat
```

The script starts:

- FastAPI backend server
- React frontend development server

You can also double-click `start.bat` from the project directory.

> The startup script assumes that the virtual environment and frontend dependencies have already been installed.

---

## 🔧 Environment Configuration

The backend uses environment variables for application configuration.

Example configuration:

```env
# Application
APP_ENV=development
SECRET_KEY=replace_with_a_secure_random_secret

# Database
DATABASE_URL=sqlite+aiosqlite:///./testsphere.db
DATABASE_URL_SYNC=sqlite:///./testsphere.db

# AI Provider
AI_PROVIDER=groq
AI_DOM_GROUNDING_ENABLED=true

# Groq
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=openai/gpt-oss-120b

# Google Gemini
GOOGLE_API_KEY=your_google_api_key

# Redis
REDIS_URL=redis://localhost:6379/0
CELERY_BROKER_URL=redis://localhost:6379/0
CELERY_RESULT_BACKEND=redis://localhost:6379/1

# Browser Automation
PLAYWRIGHT_BROWSER=chromium
TEST_TIMEOUT_SECONDS=120
PLAYWRIGHT_ACTION_TIMEOUT_MS=5000
PLAYWRIGHT_NAVIGATION_TIMEOUT_MS=10000

# File Storage
UPLOAD_DIR=./uploads
MAX_UPLOAD_SIZE_MB=100
ARTIFACT_DIR=./artifacts

# Demo Mode
DEMO_MODE=false
```

Generate a secure application secret using:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### Environment Variable Reference

| Variable | Description |
|---|---|
| `SECRET_KEY` | JWT signing secret |
| `DATABASE_URL` | Asynchronous database connection |
| `DATABASE_URL_SYNC` | Synchronous database connection |
| `AI_PROVIDER` | Selected AI provider |
| `GROQ_API_KEY` | Groq API credentials |
| `GOOGLE_API_KEY` | Gemini API credentials |
| `AI_DOM_GROUNDING_ENABLED` | Enables browser evidence for planning |
| `REDIS_URL` | Redis connection |
| `PLAYWRIGHT_BROWSER` | Browser selection |
| `TEST_TIMEOUT_SECONDS` | Test execution timeout |
| `DEMO_MODE` | Enables supported demonstration fallbacks |

### Selecting an AI Provider

#### Groq

```env
AI_PROVIDER=groq
GROQ_API_KEY=your_api_key
```

#### Google Gemini

```env
AI_PROVIDER=gemini
GOOGLE_API_KEY=your_api_key
```

Restart the backend after changing environment variables.

### Demo Mode

For supported demonstration workflows without configured AI credentials:

```env
DEMO_MODE=true
```

Leave the selected provider key unset to exercise the missing-key fallback.

Demo responses are sample outputs and should not be used to evaluate actual AI generation quality.

> Never commit `.env` files, API keys, authentication secrets or database credentials to GitHub.

---

## 🧪 Example Use Case

Consider an e-commerce application with authentication, product search, shopping cart and checkout functionality.

### User Requirement

> Test the shopping cart functionality. Verify that users can add products, update quantities, remove products and proceed to checkout. Confirm that unauthenticated users are redirected to the login page when required.

### Potential Generated Test Scenarios

| Test ID | Test Scenario | Type | Priority |
|---|---|---|---|
| TC-001 | Add a product to the cart | Positive | High |
| TC-002 | Update product quantity | Positive | High |
| TC-003 | Remove a product from the cart | Positive | High |
| TC-004 | Verify empty cart behaviour | Edge Case | Medium |
| TC-005 | Verify invalid product quantity | Negative | Medium |
| TC-006 | Verify cart subtotal | Functional | High |
| TC-007 | Verify guest checkout behaviour | Functional | High |
| TC-008 | Verify login navigation | Functional | High |

These scenarios are illustrative. Actual generated scenarios depend on available application evidence and the supplied requirements.

### Example Generated Playwright Test

```javascript
const { test, expect } = require('@playwright/test');

test('Verify guest checkout behaviour', async ({ page }) => {
    await page.goto('http://localhost:3000/products');

    await page.getByRole('button', {
        name: 'Add to Cart'
    }).first().click();

    await page.getByRole('link', {
        name: 'Cart'
    }).click();

    await page.getByRole('button', {
        name: 'Checkout'
    }).click();

    await expect(
        page.getByText('Please sign in to continue')
    ).toBeVisible();
});
```

### Example Execution Report

| Metric | Example Result |
|---|---:|
| Total Test Cases | 8 |
| Passed | 6 |
| Failed | 1 |
| Skipped | 1 |
| Pass Rate | 75% |

The above execution results demonstrate the reporting format and are not measured project benchmark results.

---

## 📚 API Documentation

TestSphere exposes REST APIs through FastAPI.

Interactive documentation is automatically generated and available when the backend is running.

### Swagger UI

```text
http://localhost:8000/api/docs
```

### ReDoc

```text
http://localhost:8000/api/redoc
```

### OpenAPI Schema

```text
http://localhost:8000/api/openapi.json
```

### Major API Groups

| API Group | Purpose |
|---|---|
| `/api/auth` | Authentication |
| `/api/projects` | Project management and analysis |
| `/api/uploads` | Source code uploads |
| `/api/test-plans` | Test generation and management |
| `/api/test-runs` | Test execution |
| `/api/artifacts` | Reports and artifacts |
| `/ws` | WebSocket communication |

### Selected API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/health` | Backend health check |
| POST | `/api/projects/analyze-and-create` | Analyze inputs and create a project |
| POST | `/api/projects/{project_id}/analyze` | Analyze an existing project |
| GET | `/api/projects/{project_id}/analysis` | Retrieve project intelligence |
| GET | `/api/projects/{project_id}/analysis/history` | Retrieve analysis history |
| POST | `/api/test-plans/generate` | Generate a test plan |
| GET | `/api/test-plans/{plan_id}` | Retrieve a test plan |
| PATCH | `/api/test-plans/{plan_id}/approve` | Approve a test plan |
| POST | `/api/test-plans/{plan_id}/generate-code` | Generate automation code |
| POST | `/api/test-runs` | Start a test run |
| GET | `/api/test-runs/{run_id}` | Retrieve execution results |
| POST | `/api/test-runs/{run_id}/cancel` | Cancel a test run |

Refer to the interactive API documentation for authentication requirements and request schemas.

---

## 📈 AI Benchmarking

> **Development Feature:** The benchmark framework is available in checkouts containing `backend/benchmarks/`.

TestSphere includes an offline evaluation framework to measure application evidence retrieval and browser execution reliability.

The objective is to establish measurable baselines before introducing additional machine learning models.

### Benchmark Dataset

| Metric | Value |
|---|---:|
| Synthetic Applications | 5 |
| Labelled Requirements | 30 |
| Development Applications | 2 |
| Validation Applications | 2 |
| Reserved Evaluation Applications | 1 |
| Evaluated Retrieval Queries | 24 |
| Executed Browser Scenarios | 24 |

### Evidence Retrieval Performance

| Metric | Development | Validation | Combined |
|---|---:|---:|---:|
| Top-1 Selector Accuracy | 8/12 | 7/12 | **62.5%** |
| Top-3 Selector Accuracy | 9/12 | 10/12 | **79.2%** |
| Mean Reciprocal Rank | 0.7625 | 0.7133 | **0.7379** |

### Browser Execution Evaluation

| Evaluation Category | Measured Result |
|---|---:|
| Original and cosmetic scenarios passed | 8/8 |
| Clearly incorrect outcomes detected | 4/4 |
| Misleading text outcomes detected | 0/4 |
| Renamed controls causing locator failures | 4/4 |
| Removed controls causing locator failures | 4/4 |

The initial benchmark identified opportunities to improve semantic retrieval, assertion precision and selector recovery.

These results measure controlled synthetic scenarios. They do not represent overall production accuracy or independently verified model performance.

### Running the Benchmark

Navigate to the backend directory and activate the virtual environment.

```bash
cd backend
```

Run the retrieval benchmark:

```bash
python -m benchmarks.baseline
```

Run the browser evaluation:

```bash
python -m benchmarks.baseline --browser
```

Run validation scenarios:

```bash
python -m benchmarks.baseline --split validation --browser
```

Export evaluation results:

```bash
python -m benchmarks.baseline --browser --output artifacts/dev-current.json
```

### Planned Evaluation Metrics

- Top-1 and Top-3 retrieval accuracy
- Mean Reciprocal Rank
- Precision and Recall
- F1-score
- Incorrect healing rate
- Requirement coverage
- False-pass rate
- Defect detection rate
- Inference latency
- AI API consumption

---

## 🧪 Running Automated Tests

TestSphere includes automated backend tests covering application analysis, AI integration, test generation and browser execution behaviour.

### Run Backend Tests

```bash
cd backend
python -m pytest -v
```

### Run Specific Test Suites

```bash
python -m pytest tests/test_prompt_token_budget.py -v
```

```bash
python -m pytest tests/test_step_result_mapping.py -v
```

```bash
python -m pytest tests/test_locator_and_scenario_execution.py -v
```

```bash
python -m pytest tests/test_feature_strategy_quality.py -v
```

### Build the Frontend

```bash
cd frontend
npm run build
```

### Run Frontend Linting

```bash
npm run lint
```

---

## 🔐 Security and Privacy

TestSphere processes application source code, browser content, testing requirements and execution artifacts.

Users should follow appropriate security practices when operating the platform.

### Credential Protection

- Store credentials in environment variables.
- Use strong and unique application secrets.
- Avoid committing sensitive configuration files.
- Rotate exposed API keys immediately.

### Authorized Testing

- Test applications you own or have permission to assess.
- Prefer development and staging environments.
- Use dedicated testing accounts.
- Review generated actions before execution.

### Source Code Privacy

- Remove sensitive files before uploading source archives.
- Avoid uploading production credentials.
- Review application evidence before using external AI providers.
- Understand the data handling policies of configured AI services.

### Execution Safety

- Review generated test plans.
- Avoid destructive operations against production systems.
- Configure appropriate execution timeouts.
- Restrict access to reports and execution artifacts.
- Isolate browser workers before shared deployment.

---

## ⚠️ Current Limitations

TestSphere is under active development.

The following limitations remain relevant.

### AI Generation Accuracy

AI-generated test plans may contain incorrect assumptions, unsupported actions or unsuitable assertions.

### Application Analysis Coverage

Static analysis depends on recognised application patterns and supported technologies. Dynamically constructed routes and complex application structures may require additional review.

### Dynamic User Interfaces

Frequently changing selectors and dynamically rendered components may affect automation reliability.

### Authentication-Dependent Workflows

Complex authentication flows, multi-factor authentication and restricted application pages may require additional configuration.

### Assertion Precision

Substring-based assertions can produce false positives when incorrect application messages contain expected text.

### Security Assessment Coverage

The security module evaluates selected evidence and cannot guarantee comprehensive vulnerability discovery.

### Machine Learning Capabilities

Custom fine-tuned models, hybrid semantic retrieval and trained failure classification remain planned improvements.

### Deployment

Production deployment requires additional infrastructure hardening, worker isolation, monitoring and scalability evaluation.

---

## 🗺️ Development Roadmap

### Phase 1 — Core Testing Platform

- [x] User authentication
- [x] Project management
- [x] Natural-language test generation
- [x] Structured test plans
- [x] Playwright automation
- [x] Background test execution
- [x] Step-level result tracking
- [x] HTML and JSON reporting

### Phase 2 — Application Intelligence

- [x] Source code ZIP analysis
- [x] Static application analysis
- [x] Live browser exploration
- [x] Component discovery
- [x] Application route identification
- [x] API endpoint discovery
- [x] Source-to-DOM matching
- [x] Project Intelligence reports
- [x] Context-aware AI generation
- [x] Token budget management

### Phase 3 — Advanced Testing Capabilities

Development implementation:

- [x] Autonomous testing strategy generation
- [x] Evidence-backed test scenarios
- [x] Test strategy validation
- [x] Human approval workflow
- [x] Local security assessment
- [x] AI evaluation framework
- [x] Synthetic benchmark dataset

### Phase 4 — Retrieval-Augmented Generation

- [ ] Local sentence embedding models
- [ ] Semantic application knowledge retrieval
- [ ] Hybrid keyword and vector search
- [ ] Project-specific vector storage
- [ ] Cross-Encoder reranking
- [ ] Semantic duplicate detection
- [ ] Retrieval accuracy evaluation

### Phase 5 — Custom Machine Learning Models

- [ ] Fine-tuned UI element matching model
- [ ] AI-powered self-healing suggestions
- [ ] Test failure classification
- [ ] Test case quality prediction
- [ ] Flaky test prediction
- [ ] Intelligent test prioritisation
- [ ] Requirement coverage analysis

### Phase 6 — Computer Vision

- [ ] Visual regression testing
- [ ] Screenshot comparison
- [ ] Layout defect detection
- [ ] Image similarity evaluation
- [ ] Deep learning-based visual comparison

### Phase 7 — Advanced AI and MLOps

- [ ] Custom test generation dataset
- [ ] Domain-specific language model fine-tuning
- [ ] LoRA and QLoRA experimentation
- [ ] Model versioning
- [ ] Experiment tracking
- [ ] Model performance monitoring
- [ ] Automated evaluation pipelines

### Phase 8 — Production and Scalability

- [ ] Production deployment
- [ ] CI/CD integration
- [ ] Distributed browser execution
- [ ] Enhanced worker isolation
- [ ] Infrastructure monitoring
- [ ] Team collaboration
- [ ] Advanced regression testing workflows

---

## 🤝 Contributing

Contributions, bug reports, feature suggestions and documentation improvements are welcome.

### How to Contribute

1. Fork the repository.
2. Create a new feature branch.
3. Implement your changes.
4. Test your implementation.
5. Commit your changes.
6. Push your feature branch.
7. Open a pull request.

```bash
git checkout -b feature/your-feature-name
```

```bash
git add <changed-files>
git commit -m "Add: your feature description"
git push origin feature/your-feature-name
```

### Contribution Guidelines

- Maintain clean and readable code.
- Follow the existing project architecture.
- Include appropriate automated tests.
- Document configuration changes.
- Avoid committing credentials or private data.
- Include reproducible examples for reported issues.
- Explain the expected behaviour of new features.

---

## 👨‍💻 Author

### Shrijesh Kumar Choubey

**B.Tech. Computer Science and Engineering**  
**Artificial Intelligence and Machine Learning**

GLA University, Mathura

TestSphere is an independent software engineering project exploring the intersection of artificial intelligence, automated software testing, application intelligence and full-stack development.

The project is designed to develop practical experience in:

- Artificial Intelligence
- Machine Learning
- Software Engineering
- Backend Architecture
- Full-Stack Development
- Browser Automation
- Application Analysis
- Distributed Task Processing
- Software Quality Assurance

[![GitHub](https://img.shields.io/badge/GitHub-Shrijeshkc2006-181717?style=for-the-badge&logo=github)](https://github.com/Shrijeshkc2006)

---

## 📄 License

A license has not yet been specified for this repository.

Please contact the author for permission regarding reuse, redistribution or commercial use.

---

<div align="center">

## ⭐ Support TestSphere

If you find this project interesting or useful, consider giving the repository a star.

Your feedback and suggestions are always appreciated.

<br/>

# 🧪 TestSphere

**Intelligent Application Analysis. Smarter Test Generation. Reliable Automation.**

*Built with Python, React, FastAPI, Playwright and Artificial Intelligence.*

<br/>

[⬆ Back to Top](#-testsphere)

</div>

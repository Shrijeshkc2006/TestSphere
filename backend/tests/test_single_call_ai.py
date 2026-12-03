import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from google.api_core.exceptions import DeadlineExceeded, ResourceExhausted, ServiceUnavailable
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.main import app
from app.database import get_db, Base
from app.auth import get_password_hash, create_access_token
from app.models import User, Project, TestPlan, TestStep
from app.services import ai_service
from app.services.ai_service import (
    generate_test_plan,
    track_gemini_requests,
    AIQuotaExceededError,
    AIResponseFormatError,
    AIServiceUnavailableError,
    AITimeoutError,
)


@pytest_asyncio.fixture
async def test_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_session() as session:
        yield session
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def client(test_db, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "AI_DOM_GROUNDING_ENABLED", False)

    async def override_get_db():
        yield test_db

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def auth_project(test_db):
    user = User(
        email="qa_single_call@example.com",
        username="qa_single_call",
        hashed_password=get_password_hash("password123"),
        is_active=True,
    )
    test_db.add(user)
    await test_db.flush()
    project = Project(
        owner_id=user.id,
        name="ShopSphere E2E Target",
        project_type="url",
        target_url="http://localhost:5175",
        framework="react",
    )
    test_db.add(project)
    await test_db.commit()
    token = create_access_token({"sub": str(user.id)})
    return user, project, {"Authorization": f"Bearer {token}"}


def _build_large_mock_payload(count: int = 45) -> str:
    test_cases = []
    steps = []
    for i in range(1, count + 1):
        tc_id = f"TC-{i:03d}"
        test_cases.append(
            {
                "id": tc_id,
                "name": f"ShopSphere Scenario {i}",
                "description": f"Verifies requirement scenario #{i} end-to-end",
                "category": "Checkout" if i % 2 == 0 else "Catalog",
                "priority": "high" if i % 3 == 0 else "medium",
                "test_type": "UI" if i % 4 else "API",
                "preconditions": ["ShopSphere storefront running on localhost:5175"],
                "steps": [f"1. Open page for scenario {i}", f"2. Verify outcome {i}"],
                "expected_result": f"Scenario {i} behaves as specified",
                "selectors": [f"[data-testid='scenario-{i}']"],
                "execution_metadata": {"scenario_index": i},
            }
        )
        steps.append(
            {
                "order": i,
                "test_case_id": tc_id,
                "title": f"Verify Scenario {i}",
                "description": f"Automated step for {tc_id}",
                "action_type": "assert_visible" if i > 1 else "navigate",
                "selector": "[data-testid='home-page']" if i > 1 else None,
                "value": "http://localhost:5175" if i == 1 else None,
                "assertion": None,
                "timeout_ms": 30000,
                "retry_count": 1,
                "is_sensitive": False,
            }
        )

    return json.dumps(
        {
            "name": "ShopSphere 45-Scenario Regression Suite",
            "total_test_cases": count,
            "test_cases": test_cases,
            "steps": steps,
            "assumptions": ["Demo storefront available on port 5175"],
            "warnings": [],
            "execution_metadata": {"suite_size": count},
        }
    )


@pytest.mark.asyncio
async def test_single_outbound_request_for_45_scenarios_and_persistence(
    client, auth_project, tmp_path, monkeypatch
):
    """Tests A, B, C & D: 45 scenarios in 1 Gemini call, persisted in DB, 0 calls on reload/codegen."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "test-key")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-2.5-flash")
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    sdk_call_count = 0
    mock_payload = _build_large_mock_payload(45)

    class FakeModel:
        def __init__(self, *args, **kwargs):
            pass

        async def generate_content_async(self, prompt, request_options=None):
            nonlocal sdk_call_count
            sdk_call_count += 1
            assert request_options and request_options.get("retry") is None
            return SimpleNamespace(
                text=mock_payload,
                candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))],
            )

    monkeypatch.setattr(ai_service.genai, "configure", lambda **kw: None)
    monkeypatch.setattr(ai_service.genai, "GenerativeModel", FakeModel)

    _, project, headers = auth_project
    large_req = "\n".join(f"{i}. Verify ShopSphere test scenario {i}." for i in range(1, 46))

    with track_gemini_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": large_req},
            headers=headers,
        )

    assert resp.status_code == 201, resp.text
    assert sdk_call_count == 1
    assert tracker.outbound_requests == 1

    data = resp.json()
    assert data["total_test_cases"] == 45
    assert len(data["test_cases"]) == 45
    assert len(data["steps"]) == 45
    assert len({tc["id"] for tc in data["test_cases"]}) == 45
    assert all(tc["expected_result"] for tc in data["test_cases"])
    assert data["execution_metadata"]["api_calls_made"] == 1

    plan_id = data["id"]

    # Reopen saved plan & generate Playwright code — MUST make 0 Gemini calls
    with track_gemini_requests() as reload_tracker:
        get_resp = await client.get(f"/api/test-plans/{plan_id}", headers=headers)
        list_resp = await client.get(f"/api/test-plans/project/{project.id}", headers=headers)
        approve_resp = await client.patch(f"/api/test-plans/{plan_id}/approve", headers=headers)
        code_resp = await client.post(f"/api/test-plans/{plan_id}/generate-code", headers=headers)

    assert get_resp.status_code == 200
    assert get_resp.json()["total_test_cases"] == 45
    assert len(get_resp.json()["test_cases"]) == 45
    assert list_resp.status_code == 200
    assert approve_resp.status_code == 200
    assert code_resp.status_code == 201
    assert "Verify Scenario 45" in code_resp.json()["content"]
    assert reload_tracker.outbound_requests == 0
    assert sdk_call_count == 1


@pytest.mark.asyncio
async def test_quota_429_single_attempt_and_preserves_existing_plans(
    client, test_db, auth_project, tmp_path, monkeypatch
):
    """Test E: Simulated 429 must NOT trigger retries, returns 429 + Retry-After, preserves existing plans."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "test-key")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-2.5-flash")
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    _, project, headers = auth_project
    existing = TestPlan(
        project_id=project.id,
        name="Existing Saved Plan",
        requirements="Keep me intact",
    )
    test_db.add(existing)
    await test_db.commit()

    sdk_attempts = 0

    class QuotaFailModel:
        def __init__(self, *args, **kwargs):
            pass

        async def generate_content_async(self, prompt, request_options=None):
            nonlocal sdk_attempts
            sdk_attempts += 1
            raise ResourceExhausted("429 Quota exceeded for quota metric. Please retry in 27s.")

    monkeypatch.setattr(ai_service.genai, "configure", lambda **kw: None)
    monkeypatch.setattr(ai_service.genai, "GenerativeModel", QuotaFailModel)

    with track_gemini_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": "Generate 20 checkout scenarios for ShopSphere"},
            headers=headers,
        )

    assert resp.status_code == 429
    assert resp.headers.get("retry-after") == "27"
    assert "27 seconds" in resp.json()["detail"]
    assert sdk_attempts == 1
    assert tracker.outbound_requests == 1

    # Existing plans must still exist untouched
    list_resp = await client.get(f"/api/test-plans/project/{project.id}", headers=headers)
    assert list_resp.status_code == 200
    assert any(p["id"] == existing.id for p in list_resp.json())


@pytest.mark.asyncio
async def test_max_tokens_truncation_raises_format_error(monkeypatch):
    """Verify MAX_TOKENS truncation fails loudly rather than returning an incomplete plan."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "test-key")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-2.5-flash")
    monkeypatch.setattr(settings, "DEMO_MODE", False)

    class TruncatedModel:
        def __init__(self, *args, **kwargs):
            pass

        async def generate_content_async(self, prompt, request_options=None):
            return SimpleNamespace(
                text='{"name": "Partial", "steps": [{"order": 1',
                candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="MAX_TOKENS"))],
            )

    monkeypatch.setattr(ai_service.genai, "configure", lambda **kw: None)
    monkeypatch.setattr(ai_service.genai, "GenerativeModel", TruncatedModel)

    with pytest.raises(AIResponseFormatError, match="max_output_tokens"):
        await generate_test_plan("Generate 50 scenarios", "http://localhost:5175")


@pytest.mark.asyncio
async def test_selectors_null_missing_empty_and_object_variants_single_call(
    client, auth_project, tmp_path, monkeypatch
):
    """Verify selectors=None, omitted selectors, selectors=[], valid selector objects/strings, and Playwright codegen."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "test-key")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    payload = json.dumps(
        {
            "name": "Mixed Selectors Plan",
            "total_test_cases": 4,
            "test_cases": [
                {
                    "id": "TC-001",
                    "name": "API health check (selectors=null)",
                    "test_type": "API",
                    "expected_result": "HTTP 200 returned",
                    "selectors": None,
                },
                {
                    "id": "TC-002",
                    "name": "URL check (selectors omitted)",
                    "test_type": "UI",
                    "expected_result": "URL contains /products",
                },
                {
                    "id": "TC-003",
                    "name": "Empty selectors list",
                    "test_type": "database",
                    "expected_result": "Order row persists",
                    "selectors": [],
                },
                {
                    "id": "TC-004",
                    "name": "Valid selector objects and strings",
                    "test_type": "UI",
                    "expected_result": "Submit succeeds",
                    "selectors": [
                        {"selector": "[data-testid='login-submit']", "strategy": "data-testid"},
                        "#login-email",
                    ],
                },
            ],
            "steps": [
                {
                    "order": 1,
                    "test_case_id": "TC-001",
                    "title": "Open storefront",
                    "action_type": "navigate",
                    "value": "http://localhost:5175",
                    "selector": None,
                },
                {
                    "order": 2,
                    "test_case_id": "TC-002",
                    "title": "Verify visible welcome text without CSS selector",
                    "action_type": "assert_text",
                    "selector": None,
                    "assertion": "ShopSphere",
                },
                {
                    "order": 3,
                    "test_case_id": "TC-004",
                    "title": "Click submit",
                    "action_type": "click",
                    "selector": "[data-testid='login-submit']",
                },
            ],
            "assumptions": None,
            "warnings": None,
        }
    )

    calls = 0

    class FakeModel:
        def __init__(self, *args, **kwargs):
            pass

        async def generate_content_async(self, prompt, request_options=None):
            nonlocal calls
            calls += 1
            return SimpleNamespace(
                text=payload,
                candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))],
            )

    monkeypatch.setattr(ai_service.genai, "configure", lambda **kw: None)
    monkeypatch.setattr(ai_service.genai, "GenerativeModel", FakeModel)

    _, project, headers = auth_project
    with track_gemini_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": "Test API, DB, URL and login selectors"},
            headers=headers,
        )

    assert resp.status_code == 201, resp.text
    assert calls == 1
    assert tracker.outbound_requests == 1

    data = resp.json()
    tcs = data["test_cases"]
    assert tcs[0]["selectors"] == []
    assert tcs[1]["selectors"] == []
    assert tcs[2]["selectors"] == []
    assert tcs[3]["selectors"] == [
        {"selector": "[data-testid='login-submit']", "strategy": "data-testid"},
        "#login-email",
    ]

    # Downstream code generation and saved retrieval work cleanly with empty selectors & 0 AI calls
    code_resp = await client.post(f"/api/test-plans/{data['id']}/generate-code", headers=headers)
    assert code_resp.status_code == 201
    assert "page.getByText(\"ShopSphere\")" in code_resp.json()["content"]
    assert calls == 1


@pytest.mark.parametrize(
    "bad_selectors",
    [
        "not-a-list",
        123,
        [123],
        [None],
        [""],
        [{}],
        [{"strategy": "css"}],
    ],
)
def test_invalid_selector_data_rejected(bad_selectors):
    """Verify invalid selector payloads are rejected instead of silently accepted."""
    from pydantic import ValidationError
    from app.services.ai_service import AITestCase

    with pytest.raises(ValidationError):
        AITestCase(
            id="TC-BAD",
            name="Invalid selector case",
            expected_result="Should fail validation",
            selectors=bad_selectors,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("exc_factory", "expected_status", "expected_phrase"),
    [
        (
            lambda: ServiceUnavailable("503 Service temporarily unavailable due to high demand."),
            503,
            "503",
        ),
        (
            lambda: DeadlineExceeded("504 Deadline Exceeded waiting for model response."),
            504,
            "504",
        ),
        (
            lambda: ResourceExhausted(
                "429 Quota exceeded for quota metric 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'."
            ),
            429,
            "daily quota",
        ),
    ],
)
async def test_gemini_error_classification_single_attempt_and_zero_db_writes(
    client, test_db, auth_project, tmp_path, monkeypatch, exc_factory, expected_status, expected_phrase
):
    """Verify 503/504/daily-429 map accurately, make exactly 1 outbound request, and write 0 DB rows or files."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "test-key")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-3.5-flash")
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    sdk_attempts = 0

    class FailingModel:
        def __init__(self, *args, **kwargs):
            pass

        async def generate_content_async(self, prompt, request_options=None):
            nonlocal sdk_attempts
            sdk_attempts += 1
            raise exc_factory()

    monkeypatch.setattr(ai_service.genai, "configure", lambda **kw: None)
    monkeypatch.setattr(ai_service.genai, "GenerativeModel", FailingModel)

    _, project, headers = auth_project

    with track_gemini_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": "Verify checkout flow"},
            headers=headers,
        )

    assert resp.status_code == expected_status, resp.text
    assert expected_phrase in resp.json()["detail"].lower()
    assert sdk_attempts == 1
    assert tracker.outbound_requests == 1

    # Confirm zero database writes and zero artifact metadata files on failed generation
    plans = (await test_db.execute(select(TestPlan))).scalars().all()
    steps = (await test_db.execute(select(TestStep))).scalars().all()
    assert plans == []
    assert steps == []
    plans_dir = tmp_path / "plans"
    assert not plans_dir.exists() or list(plans_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_gemini_timeout_setting_propagated_to_sdk(monkeypatch):
    """Verify configured GEMINI_TIMEOUT_SECONDS flows to SDK request_options with retry=None."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "test-key")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-3.5-flash")
    monkeypatch.setattr(settings, "GEMINI_TIMEOUT_SECONDS", 45)
    monkeypatch.setattr(settings, "DEMO_MODE", False)

    seen_options = []
    payload = json.dumps(
        {
            "name": "Configured Timeout Plan",
            "total_test_cases": 1,
            "test_cases": [
                {
                    "id": "TC-001",
                    "name": "Open homepage",
                    "expected_result": "Homepage loads",
                    "selectors": [],
                }
            ],
            "steps": [
                {
                    "order": 1,
                    "test_case_id": "TC-001",
                    "title": "Navigate home",
                    "action_type": "navigate",
                    "value": "http://localhost:5175",
                }
            ],
        }
    )

    class InspectOptionsModel:
        def __init__(self, *args, **kwargs):
            pass

        async def generate_content_async(self, prompt, request_options=None):
            seen_options.append(request_options)
            return SimpleNamespace(
                text=payload,
                candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))],
            )

    monkeypatch.setattr(ai_service.genai, "configure", lambda **kw: None)
    monkeypatch.setattr(ai_service.genai, "GenerativeModel", InspectOptionsModel)

    with track_gemini_requests() as tracker:
        plan = await generate_test_plan("Open homepage", "http://localhost:5175")

    assert tracker.outbound_requests == 1
    assert seen_options == [{"retry": None, "timeout": 45}]
    assert plan.total_test_cases == 1
    assert plan.steps[0].title == "Navigate home"

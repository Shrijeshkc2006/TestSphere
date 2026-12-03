import json
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.auth import get_password_hash, create_access_token
from app.database import get_db, Base
from app.main import app
from app.models import User, Project, TestPlan, TestStep
from app.services import ai_service
from app.services.ai_service import (
    AIAuthenticationError,
    AIConfigurationError,
    AIResponseFormatError,
    generate_test_plan,
    track_ai_requests,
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
        email="groq_tester@example.com",
        username="groq_tester",
        hashed_password=get_password_hash("password123"),
        is_active=True,
    )
    test_db.add(user)
    await test_db.flush()

    project = Project(
        owner_id=user.id,
        name="ShopSphere Groq Suite",
        project_type="url",
        target_url="http://localhost:5175",
        framework="React + Vite",
        description="E-commerce app under Groq test generation",
    )
    test_db.add(project)
    await test_db.commit()
    token = create_access_token({"sub": str(user.id)})
    return user, project, {"Authorization": f"Bearer {token}"}


def _build_comprehensive_groq_plan_json() -> str:
    return json.dumps(
        {
            "name": "ShopSphere Auth & Checkout Coverage Plan",
            "total_test_cases": 4,
            "test_cases": [
                {
                    "id": "TC-001",
                    "name": "Positive user login with valid credentials",
                    "description": "Verify valid user logs in and lands on dashboard",
                    "category": "Authentication",
                    "priority": "critical",
                    "test_type": "authentication",
                    "preconditions": ["Registered account exists"],
                    "steps": ["1. Open /login", "2. Enter valid credentials", "3. Submit"],
                    "expected_result": "User is redirected to /account",
                    "selectors": ["[data-testid='email-input']", "[data-testid='login-submit']"],
                    "execution_metadata": {"estimated_duration_s": 8, "requires_auth": False},
                },
                {
                    "id": "TC-002",
                    "name": "Negative login with wrong password",
                    "description": "Verify invalid password shows inline error",
                    "category": "Authentication",
                    "priority": "high",
                    "test_type": "authentication",
                    "preconditions": ["Registered account exists"],
                    "steps": ["1. Open /login", "2. Enter wrong password", "3. Submit"],
                    "expected_result": "Inline authentication error is displayed",
                    "selectors": ["[data-testid='login-error']"],
                    "execution_metadata": {"estimated_duration_s": 6, "requires_auth": False},
                },
                {
                    "id": "TC-003",
                    "name": "Boundary quantity update in cart (qty=99)",
                    "description": "Verify upper quantity boundary recalculates subtotal",
                    "category": "Cart",
                    "priority": "medium",
                    "test_type": "UI",
                    "preconditions": ["Cart contains one item"],
                    "steps": ["1. Open /cart", "2. Set quantity to 99", "3. Verify subtotal"],
                    "expected_result": "Subtotal reflects 99 units accurately",
                    "selectors": ["[data-testid='qty-input']"],
                    "execution_metadata": {"estimated_duration_s": 10, "requires_auth": True},
                },
                {
                    "id": "TC-004",
                    "name": "Edge case empty cart checkout guard",
                    "description": "Verify checkout cannot proceed with empty cart",
                    "category": "Checkout",
                    "priority": "high",
                    "test_type": "UI",
                    "preconditions": ["Cart is empty"],
                    "steps": ["1. Open /checkout", "2. Check guard banner"],
                    "expected_result": "Empty cart guard prevents order submission",
                    "selectors": [],
                    "execution_metadata": {"estimated_duration_s": 5, "requires_auth": True},
                },
            ],
            "steps": [
                {
                    "order": 1,
                    "test_case_id": "TC-001",
                    "title": "Navigate to login page",
                    "description": "Open storefront login route",
                    "action_type": "navigate",
                    "selector": None,
                    "value": "http://localhost:5175/login",
                    "assertion": None,
                    "timeout_ms": 30000,
                    "retry_count": 2,
                    "is_sensitive": False,
                },
                {
                    "order": 2,
                    "test_case_id": "TC-001",
                    "title": "Fill user email",
                    "description": None,
                    "action_type": "fill",
                    "selector": "[data-testid='email-input']",
                    "value": "buyer@shopsphere.test",
                    "assertion": None,
                    "timeout_ms": 30000,
                    "retry_count": 2,
                    "is_sensitive": False,
                },
                {
                    "order": 3,
                    "test_case_id": "TC-001",
                    "title": "Fill password",
                    "description": None,
                    "action_type": "fill",
                    "selector": "[data-testid='password-input']",
                    "value": "SecretPass123!",
                    "assertion": None,
                    "timeout_ms": 30000,
                    "retry_count": 2,
                    "is_sensitive": True,
                },
                {
                    "order": 4,
                    "test_case_id": "TC-001",
                    "title": "Submit login form",
                    "description": None,
                    "action_type": "click",
                    "selector": "[data-testid='login-submit']",
                    "value": None,
                    "assertion": None,
                    "timeout_ms": 30000,
                    "retry_count": 2,
                    "is_sensitive": False,
                },
                {
                    "order": 5,
                    "test_case_id": "TC-001",
                    "title": "Verify account redirect",
                    "description": None,
                    "action_type": "assert_url",
                    "selector": None,
                    "value": None,
                    "assertion": "/account",
                    "timeout_ms": 30000,
                    "retry_count": 2,
                    "is_sensitive": False,
                },
            ],
            "assumptions": ["ShopSphere demo server is running on port 5175"],
            "warnings": [],
            "execution_metadata": {
                "coverage_areas": ["UI", "authentication", "boundary", "edge_cases"],
                "parallelizable": False,
            },
        }
    )


def _install_fake_groq_client(monkeypatch, handler):
    captured_requests = []
    timeouts = []

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            timeouts.append(kwargs.get("timeout"))

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, json=None):
            captured_requests.append({"url": url, "headers": headers or {}, "json": json or {}})
            return handler(url, headers or {}, json or {})

    monkeypatch.setattr(ai_service.httpx, "AsyncClient", FakeAsyncClient)
    return captured_requests, timeouts


@pytest.mark.asyncio
async def test_groq_primary_generation_strict_schema_coverage_and_sequential_steps(
    client, auth_project, tmp_path, monkeypatch
):
    """Verify Groq default generation uses strict json_schema, single call, full coverage, and sequential steps."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_mocked_unit_key")
    monkeypatch.setattr(settings, "GROQ_BASE_URL", "https://api.groq.com/openai/v1")
    monkeypatch.setattr(settings, "GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(settings, "GROQ_TIMEOUT_SECONDS", 90)
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    plan_json = _build_comprehensive_groq_plan_json()

    def ok_handler(url, headers, payload):
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test-1",
                "model": "openai/gpt-oss-120b",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": plan_json},
                    }
                ],
            },
        )

    captured_requests, timeouts = _install_fake_groq_client(monkeypatch, ok_handler)
    _, project, headers = auth_project

    with track_ai_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={
                "project_id": project.id,
                "requirements": "Test positive login, negative wrong password, cart quantity=99 boundary, and empty cart checkout guard.",
            },
            headers=headers,
        )

    assert resp.status_code == 201, resp.text
    assert len(captured_requests) == 1
    assert tracker.outbound_requests == 1
    assert tracker.last_provider == "groq"
    assert tracker.last_model == "openai/gpt-oss-120b"
    assert timeouts == [90]

    req = captured_requests[0]
    assert req["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert req["headers"]["Authorization"] == "Bearer gsk_mocked_unit_key"
    assert req["json"]["model"] == "openai/gpt-oss-120b"
    assert req["json"]["response_format"]["type"] == "json_schema"
    assert req["json"]["response_format"]["json_schema"]["strict"] is True

    body = resp.json()
    assert body["total_test_cases"] == 4
    assert [tc["id"] for tc in body["test_cases"]] == ["TC-001", "TC-002", "TC-003", "TC-004"]
    assert [s["order"] for s in body["steps"]] == [1, 2, 3, 4, 5]
    assert body["steps"][2]["is_sensitive"] is True
    assert body["execution_metadata"]["provider_used"] == "groq"
    assert body["execution_metadata"]["model_used"] == "openai/gpt-oss-120b"
    assert body["execution_metadata"]["api_calls_made"] == 1

    # Downstream reload & Playwright codegen require 0 AI calls
    with track_ai_requests() as codegen_tracker:
        get_resp = await client.get(f"/api/test-plans/{body['id']}", headers=headers)
        code_resp = await client.post(f"/api/test-plans/{body['id']}/generate-code", headers=headers)

    assert get_resp.status_code == 200
    assert code_resp.status_code == 201
    assert "Navigate to login page" in code_resp.json()["content"]
    assert codegen_tracker.outbound_requests == 0


@pytest.mark.asyncio
async def test_groq_non_strict_model_uses_json_object_mode_single_call(monkeypatch):
    """Verify non-strict Groq models fall back to json_object mode in the single outbound call."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_mocked_unit_key")
    monkeypatch.setattr(settings, "GROQ_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.setattr(settings, "DEMO_MODE", False)

    plan_json = _build_comprehensive_groq_plan_json()
    captured_requests, _ = _install_fake_groq_client(
        monkeypatch,
        lambda url, h, p: httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": plan_json}}],
            },
        ),
    )

    with track_ai_requests() as tracker:
        plan = await generate_test_plan("Verify login and cart", "http://localhost:5175")

    assert tracker.outbound_requests == 1
    assert len(captured_requests) == 1
    assert captured_requests[0]["json"]["response_format"] == {"type": "json_object"}
    assert plan.total_test_cases == 4


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "response_headers", "response_json", "expected_http", "expected_phrase"),
    [
        (
            401,
            {},
            {"error": {"message": "Invalid API Key", "type": "invalid_request_error"}},
            503,
            "http 401",
        ),
        (
            429,
            {"Retry-After": "19"},
            {"error": {"message": "Rate limit reached for model. Please retry in 19s."}},
            429,
            "19 seconds",
        ),
        (
            503,
            {},
            {"error": {"message": "Groq inference cluster overloaded"}},
            503,
            "503",
        ),
        (
            504,
            {},
            {"error": {"message": "Upstream gateway timeout"}},
            504,
            "504",
        ),
    ],
)
async def test_groq_http_error_mapping_single_call_and_zero_db_writes(
    client,
    test_db,
    auth_project,
    tmp_path,
    monkeypatch,
    status_code,
    response_headers,
    response_json,
    expected_http,
    expected_phrase,
):
    """Verify Groq 401/429/503/504 map cleanly, issue 1 outbound request, and leave DB & artifacts clean."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_mocked_unit_key")
    monkeypatch.setattr(settings, "GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    captured_requests, _ = _install_fake_groq_client(
        monkeypatch,
        lambda u, h, p: httpx.Response(status_code, headers=response_headers, json=response_json),
    )

    _, project, headers = auth_project

    with track_ai_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": "Verify checkout flow"},
            headers=headers,
        )

    assert resp.status_code == expected_http, resp.text
    assert expected_phrase in resp.json()["detail"].lower()
    if status_code == 429:
        assert resp.headers.get("retry-after") == "19"
    assert len(captured_requests) == 1
    assert tracker.outbound_requests == 1

    plans = (await test_db.execute(select(TestPlan))).scalars().all()
    steps = (await test_db.execute(select(TestStep))).scalars().all()
    assert plans == []
    assert steps == []
    plans_dir = tmp_path / "plans"
    assert not plans_dir.exists() or list(plans_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_groq_timeout_exception_returns_504_with_zero_writes(
    client, test_db, auth_project, tmp_path, monkeypatch
):
    """Verify httpx timeout raises 504 with configurable timeout, 1 outbound call, and 0 DB writes."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_mocked_unit_key")
    monkeypatch.setattr(settings, "GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(settings, "GROQ_TIMEOUT_SECONDS", 33)
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    def timeout_handler(url, headers, payload):
        raise httpx.ReadTimeout("timed out reading Groq stream")

    captured_requests, timeouts = _install_fake_groq_client(monkeypatch, timeout_handler)
    _, project, headers = auth_project

    with track_ai_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": "Verify checkout payment flow"},
            headers=headers,
        )

    assert resp.status_code == 504
    assert "timed out" in resp.json()["detail"].lower()
    assert timeouts == [33]
    assert len(captured_requests) == 1
    assert tracker.outbound_requests == 1
    assert (await test_db.execute(select(TestPlan))).scalars().all() == []
    assert (await test_db.execute(select(TestStep))).scalars().all() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_response",
    [
        httpx.Response(
            200,
            json={"choices": [{"finish_reason": "length", "message": {"content": '{"name": "Cut'}}]},
        ),
        httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content": "Not valid JSON"}}]},
        ),
        httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content": ""}}]},
        ),
        httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "name": "Bad Schema Plan",
                                    "test_cases": [],
                                    "steps": [{"order": 1, "title": "Bad", "action_type": "fly_to_moon"}],
                                }
                            )
                        },
                    }
                ]
            },
        ),
    ],
)
async def test_groq_invalid_or_incomplete_responses_return_502_with_zero_writes(
    client, test_db, auth_project, tmp_path, monkeypatch, bad_response
):
    """Verify truncated, non-JSON, empty, or schema-invalid Groq responses return 502 with 0 DB writes."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_mocked_unit_key")
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    captured_requests, _ = _install_fake_groq_client(monkeypatch, lambda u, h, p: bad_response)
    _, project, headers = auth_project

    with track_ai_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": "Verify order history"},
            headers=headers,
        )

    assert resp.status_code == 502, resp.text
    assert len(captured_requests) == 1
    assert tracker.outbound_requests == 1
    assert (await test_db.execute(select(TestPlan))).scalars().all() == []
    assert (await test_db.execute(select(TestStep))).scalars().all() == []
    plans_dir = tmp_path / "plans"
    assert not plans_dir.exists() or list(plans_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_groq_auth_401_raises_authentication_error_even_if_demo_mode_enabled(monkeypatch):
    """Verify 401 from Groq raises AIAuthenticationError and does not silently fall back."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_bad_key")
    monkeypatch.setattr(settings, "DEMO_MODE", True)

    _install_fake_groq_client(
        monkeypatch,
        lambda u, h, p: httpx.Response(401, json={"error": {"message": "Invalid API Key"}}),
    )

    with pytest.raises(AIAuthenticationError, match="HTTP 401"):
        await generate_test_plan("Verify login", "http://localhost:5175")


@pytest.mark.asyncio
async def test_manual_gemini_provider_selection_isolated_from_groq(
    client, auth_project, tmp_path, monkeypatch
):
    """Verify AI_PROVIDER=gemini manually routes to Gemini without needing GROQ_API_KEY or fallback."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "test-gemini-key")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-3.5-flash")
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    gemini_calls = 0
    payload = _build_comprehensive_groq_plan_json()

    class FakeGeminiModel:
        def __init__(self, *args, **kwargs):
            pass

        async def generate_content_async(self, prompt, request_options=None):
            nonlocal gemini_calls
            gemini_calls += 1
            return SimpleNamespace(
                text=payload,
                candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))],
            )

    groq_requests, _ = _install_fake_groq_client(
        monkeypatch,
        lambda u, h, p: pytest.fail("Groq client must not be called when AI_PROVIDER=gemini"),
    )
    monkeypatch.setattr(ai_service.genai, "configure", lambda **kw: None)
    monkeypatch.setattr(ai_service.genai, "GenerativeModel", FakeGeminiModel)

    _, project, headers = auth_project

    with track_ai_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": "Verify login and checkout"},
            headers=headers,
        )

    assert resp.status_code == 201, resp.text
    assert gemini_calls == 1
    assert len(groq_requests) == 0
    assert tracker.outbound_requests == 1
    assert tracker.last_provider == "gemini"
    assert resp.json()["execution_metadata"]["provider_used"] == "gemini"
    assert resp.json()["execution_metadata"]["model_used"] == "gemini-3.5-flash"


@pytest.mark.asyncio
async def test_unsupported_ai_provider_fails_loudly_without_fallback(monkeypatch):
    """Verify unsupported AI_PROVIDER fails loudly with AIConfigurationError and 0 outbound calls."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "unknown-provider")
    monkeypatch.setattr(settings, "DEMO_MODE", True)

    with track_ai_requests() as tracker:
        with pytest.raises(AIConfigurationError, match="Unsupported AI_PROVIDER"):
            await generate_test_plan("Verify checkout", "http://localhost:5175")

    assert tracker.outbound_requests == 0


@pytest.mark.asyncio
async def test_groq_large_plan_120_steps_every_step_has_title_and_persists(
    client, test_db, auth_project, tmp_path, monkeypatch
):
    """Verify 117+ step Groq plans enforce title in schema/prompts, validate all steps, and persist all 120 steps."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_mocked_unit_key")
    monkeypatch.setattr(settings, "GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    test_cases = [
        {
            "id": f"TC-{idx:03d}",
            "name": f"ShopSphere Scenario {idx}",
            "description": f"Verify flow {idx}",
            "category": "Catalog",
            "priority": "medium",
            "test_type": "UI",
            "preconditions": [],
            "steps": [f"Step group for TC-{idx:03d}"],
            "expected_result": f"Flow {idx} succeeds",
            "selectors": [f"[data-testid='target-{idx}']"],
            "execution_metadata": {"estimated_duration_s": 5, "requires_auth": False},
        }
        for idx in range(1, 31)
    ]
    steps = [
        {
            "order": i,
            "title": f"Execute action for step {i}",
            "test_case_id": f"TC-{((i - 1) // 4) + 1:03d}",
            "description": None,
            "action_type": "click" if i % 2 else "assert_visible",
            "selector": f"[data-testid='btn-{i}']",
            "value": None,
            "assertion": None,
            "timeout_ms": 30000,
            "retry_count": 2,
            "is_sensitive": False,
        }
        for i in range(1, 121)
    ]
    large_payload = json.dumps(
        {
            "name": "ShopSphere Large 120-Step Plan",
            "total_test_cases": 30,
            "test_cases": test_cases,
            "steps": steps,
            "assumptions": ["ShopSphere running locally"],
            "warnings": [],
            "execution_metadata": {"coverage_areas": ["UI"], "parallelizable": False},
        }
    )

    captured_requests, _ = _install_fake_groq_client(
        monkeypatch,
        lambda u, h, p: httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content": large_payload}}]},
        ),
    )
    _, project, headers = auth_project

    with track_ai_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": "Generate full 30-scenario 120-step regression suite"},
            headers=headers,
        )

    assert resp.status_code == 201, resp.text
    assert len(captured_requests) == 1
    assert tracker.outbound_requests == 1

    # Inspect schema & prompt sent to Groq
    req_json = captured_requests[0]["json"]
    schema_steps = req_json["response_format"]["json_schema"]["schema"]["properties"]["steps"]["items"]
    assert "title" in schema_steps["required"]
    assert schema_steps["additionalProperties"] is False
    sys_msg = req_json["messages"][0]["content"]
    user_msg = req_json["messages"][1]["content"]
    assert 'EVERY step object in `steps` MUST contain a non-empty `"title"`' in sys_msg
    assert '"title": "Fill customer email input"' in user_msg

    body = resp.json()
    assert body["total_test_cases"] == 30
    assert len(body["steps"]) == 120
    assert all(isinstance(s["title"], str) and len(s["title"].strip()) > 0 for s in body["steps"])
    assert [s["order"] for s in body["steps"]] == list(range(1, 121))
    saved_steps = (await test_db.execute(select(TestStep))).scalars().all()
    assert len(saved_steps) == 120


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_step", [{"order": 117, "action_type": "click"}, {"order": 117, "title": "   ", "action_type": "screenshot"}])
async def test_missing_or_blank_step_title_detected_with_zero_writes(
    client, test_db, auth_project, tmp_path, monkeypatch, bad_step
):
    """Verify missing/blank title without sufficient context fails validation at step 117 with 0 DB/artifact writes."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_mocked_unit_key")
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    valid_steps = [
        {
            "order": i,
            "title": f"Step {i} action",
            "test_case_id": "TC-001",
            "description": None,
            "action_type": "click",
            "selector": f"#item-{i}",
            "value": None,
            "assertion": None,
            "timeout_ms": 30000,
            "retry_count": 2,
            "is_sensitive": False,
        }
        for i in range(1, 117)
    ]
    valid_steps.append(bad_step)

    payload = json.dumps(
        {
            "name": "Missing Title At 117",
            "total_test_cases": 1,
            "test_cases": [
                {
                    "id": "TC-001",
                    "name": "Large suite",
                    "expected_result": "All steps pass",
                    "selectors": [],
                }
            ],
            "steps": valid_steps,
        }
    )

    captured_requests, _ = _install_fake_groq_client(
        monkeypatch,
        lambda u, h, p: httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content": payload}}]},
        ),
    )
    _, project, headers = auth_project

    with track_ai_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": "Run 117 step end-to-end suite"},
            headers=headers,
        )

    assert resp.status_code == 502, resp.text
    detail = resp.json()["detail"].lower()
    assert "title" in detail
    assert "117" in detail or "116" in detail
    assert len(captured_requests) == 1
    assert tracker.outbound_requests == 1
    assert (await test_db.execute(select(TestPlan))).scalars().all() == []
    assert (await test_db.execute(select(TestStep))).scalars().all() == []
    plans_dir = tmp_path / "plans"
    assert not plans_dir.exists() or list(plans_dir.iterdir()) == []


def test_deterministic_step_title_normalization_preserves_meaning_and_hides_secrets():
    """Verify safe deterministic title derivation uses real description/target and never exposes sensitive values."""
    from app.services.ai_service import AITestStep

    from_desc = AITestStep(
        order=1,
        description="Verify order confirmation banner appears",
        action_type="assert_visible",
        selector="[data-testid='order-banner']",
    )
    assert from_desc.title == "Verify order confirmation banner appears"

    from_sensitive_fill = AITestStep(
        order=2,
        title="",
        action_type="fill",
        selector="[data-testid='password-input']",
        value="SuperSecretPassword!",
        is_sensitive=True,
    )
    assert from_sensitive_fill.title == "Fill [data-testid='password-input']"
    assert "SuperSecretPassword!" not in from_sensitive_fill.title


@pytest.mark.asyncio
async def test_groq_400_missing_title_schema_error_rejected_cleanly_zero_writes(
    client, test_db, auth_project, tmp_path, monkeypatch
):
    """Verify Groq HTTP 400 missing-title json_validate_failed makes 1 request, returns 502, and writes 0 rows."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_mocked_unit_key")
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    captured_requests, _ = _install_fake_groq_client(
        monkeypatch,
        lambda u, h, p: httpx.Response(
            400,
            json={
                "error": {
                    "code": "json_validate_failed",
                    "message": (
                        "Generated JSON does not match the expected schema. Error: "
                        "jsonschema: '/steps/116' does not validate with /properties/steps/items/required: missing properties: 'title'"
                    ),
                    "failed_generation": '{"steps":[{"order":117,"action_type":"click"}]}',
                }
            },
        ),
    )
    _, project, headers = auth_project

    with track_ai_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": "Generate massive 120 step test plan"},
            headers=headers,
        )

    assert resp.status_code == 502
    assert "/steps/116" in resp.json()["detail"]
    assert "missing properties: 'title'" in resp.json()["detail"]
    assert len(captured_requests) == 1
    assert tracker.outbound_requests == 1
    assert (await test_db.execute(select(TestPlan))).scalars().all() == []
    assert (await test_db.execute(select(TestStep))).scalars().all() == []
    plans_dir = tmp_path / "plans"
    assert not plans_dir.exists() or list(plans_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_unambiguous_string_order_normalized_while_malformed_order_rejected(
    client, test_db, auth_project, tmp_path, monkeypatch
):
    """
    Verify unambiguous digit strings like '60' normalize deterministically to integer 60
    across large plans, while ambiguous/non-numeric/boolean values fail with 0 DB writes.
    """
    from app.config import settings
    from app.services.ai_service import AITestStep, _GROQ_TEST_PLAN_JSON_SCHEMA

    assert _GROQ_TEST_PLAN_JSON_SCHEMA["properties"]["steps"]["items"]["properties"]["order"]["type"] == "integer"

    monkeypatch.setattr(settings, "AI_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_mocked_unit_key")
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    # Direct Pydantic checks: reject booleans, floats, non-integer strings, None
    for bad_val in (True, False, 60.5, "step-60", "sixty", "", None, 0):
        with pytest.raises(ValueError):
            AITestStep(order=bad_val, title="Bad order", action_type="click", selector="#btn")

    # End-to-end 65-step plan where step 60 has unambiguous string "60"
    steps = [
        {
            "order": "60" if i == 60 else i,
            "title": f"Step {i} verify",
            "test_case_id": "TC-001",
            "description": None,
            "action_type": "click",
            "selector": f"#item-{i}",
            "value": None,
            "assertion": None,
            "timeout_ms": "30000" if i == 60 else 30000,
            "retry_count": "2" if i == 60 else 2,
            "is_sensitive": False,
        }
        for i in range(1, 66)
    ]
    payload = json.dumps({
        "name": "65 Step Numeric Order Normalization",
        "total_test_cases": "1",
        "test_cases": [{"id": "TC-001", "name": "Large Flow", "expected_result": "Passes", "selectors": []}],
        "steps": steps,
    })

    captured_requests, _ = _install_fake_groq_client(
        monkeypatch,
        lambda u, h, p: httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": payload}}]}),
    )
    _, project, headers = auth_project

    with track_ai_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": "Execute 65 step flow"},
            headers=headers,
        )

    assert resp.status_code == 201, resp.text
    assert tracker.outbound_requests == 1
    assert len(captured_requests) == 1
    req_schema = captured_requests[0]["json"]["response_format"]["json_schema"]
    assert req_schema["strict"] is True
    assert req_schema["schema"]["properties"]["steps"]["items"]["properties"]["order"]["type"] == "integer"
    assert [s["order"] for s in resp.json()["steps"]] == list(range(1, 66))

    # Ambiguous string-order must fail cleanly with 0 additional DB writes
    bad_payload = json.dumps({
        "name": "Malformed String Order",
        "total_test_cases": 1,
        "test_cases": [{"id": "TC-001", "name": "Bad Order", "expected_result": "Fails", "selectors": []}],
        "steps": [{"order": "step-60", "title": "Click item", "action_type": "click", "selector": "#btn"}],
    })
    _install_fake_groq_client(
        monkeypatch,
        lambda u, h, p: httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": bad_payload}}]}),
    )
    with track_ai_requests() as bad_tracker:
        bad_resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": "Invalid step order format"},
            headers=headers,
        )
    assert bad_resp.status_code == 502
    assert bad_tracker.outbound_requests == 1
    saved_plans = (await test_db.execute(select(TestPlan))).scalars().all()
    assert len(saved_plans) == 1


@pytest.mark.asyncio
async def test_missing_order_field_rejected_cleanly_zero_writes(
    client, test_db, auth_project, tmp_path, monkeypatch
):
    """Verify missing 'order' field in an AI step is rejected loudly rather than silently defaulted."""
    from app.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_mocked_unit_key")
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    payload = json.dumps({
        "name": "Missing Order Plan",
        "total_test_cases": 1,
        "test_cases": [{"id": "TC-001", "name": "Check", "expected_result": "Fails", "selectors": []}],
        "steps": [
            {"order": 1, "title": "Navigate home", "action_type": "navigate", "value": "http://localhost:5175"},
            {"title": "Missing order click", "action_type": "click", "selector": "#btn"},
        ],
    })
    _install_fake_groq_client(
        monkeypatch,
        lambda u, h, p: httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": payload}}]}),
    )
    _, project, headers = auth_project

    with track_ai_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": "Test missing order rejection"},
            headers=headers,
        )

    assert resp.status_code == 502
    assert "order" in resp.json()["detail"].lower()
    assert tracker.outbound_requests == 1
    assert (await test_db.execute(select(TestPlan))).scalars().all() == []
    assert (await test_db.execute(select(TestStep))).scalars().all() == []


@pytest.mark.asyncio
async def test_groq_400_string_order_at_step_59_rejected_with_diagnostics_zero_writes(
    client, test_db, auth_project, tmp_path, monkeypatch
):
    """Verify Groq HTTP 400 /steps/59/order type failure extracts failing step diagnostics, makes 1 request, writes 0 rows."""
    from app.config import settings
    from app.services.ai_service import _extract_failed_node_preview

    monkeypatch.setattr(settings, "AI_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_mocked_unit_key")
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    failed_steps = [
        {"order": "60" if i == 59 else i + 1, "title": f"Step {i + 1}", "action_type": "click", "selector": f"#s{i}"}
        for i in range(62)
    ]
    failed_gen_str = json.dumps({"steps": failed_steps})
    err_msg = (
        "Generated JSON does not match the expected schema. Error: "
        "jsonschema: '/steps/59/order' does not validate: Expected type: integer, Received type: string"
    )
    preview = _extract_failed_node_preview(failed_gen_str, err_msg)
    assert preview is not None and '"order": "60"' in preview

    captured_requests, _ = _install_fake_groq_client(
        monkeypatch,
        lambda u, h, p: httpx.Response(
            400,
            json={
                "error": {
                    "code": "json_validate_failed",
                    "message": err_msg,
                    "failed_generation": failed_gen_str,
                }
            },
        ),
    )
    _, project, headers = auth_project

    with track_ai_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": "Generate large 60+ step e-commerce flow"},
            headers=headers,
        )

    assert resp.status_code == 502
    assert "/steps/59/order" in resp.json()["detail"]
    assert len(captured_requests) == 1
    assert tracker.outbound_requests == 1
    assert (await test_db.execute(select(TestPlan))).scalars().all() == []
    assert (await test_db.execute(select(TestStep))).scalars().all() == []

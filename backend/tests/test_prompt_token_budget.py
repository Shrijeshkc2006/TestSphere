import json
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.auth import create_access_token, get_password_hash
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import Project, ProjectAnalysis, ProjectType, User
from app.services import ai_service
from app.services.playwright_connectivity import DOMInspectionResult
from app.services.project_intelligence_context import (
    DEFAULT_TOTAL_INPUT_TOKEN_BUDGET,
    HARD_INPUT_TOKEN_CEILING,
    assemble_budgeted_generation_context,
    estimate_tokens,
    select_relevant_project_intelligence,
)


def _build_small_analysis() -> dict:
    return {
        "overview": {"framework_summary": "React + Express"},
        "match_validation": {"match_status": "strong_match"},
        "pages_and_routes": {
            "combined": [
                {"route": "/", "accessibility_status": "explored", "http_status": 200, "connected_components": ["HomePage"]},
                {"route": "/products", "accessibility_status": "explored", "http_status": 200, "connected_components": ["ProductsPage"]},
            ]
        },
        "components": [
            {"name": "ProductsPage", "source_file": "src/pages/ProductsPage.jsx", "routes": ["/products"], "parent_components": [], "child_components": [{"name": "ProductCard"}], "live_element_count": 3},
        ],
        "features_and_functionality": {
            "features": [
                {"name": "Search, Filtering & Sorting", "status": "confirmed", "confidence": 0.94, "related_routes": ["/products"], "related_components": ["ProductsPage"], "related_db_models": ["Product"]},
            ]
        },
        "ui_element_inventory": {
            "live_elements": [
                {
                    "page_route": "/products",
                    "tag": "input",
                    "role": "textbox",
                    "accessible_name": "Search products",
                    "primary_selector": '[data-testid="search-input"]',
                    "primary_match_count": 1,
                    "global_match_count": 1,
                    "confidence": 0.96,
                    "source_component": "ProductsPage",
                }
            ],
            "select_controls": [
                {
                    "page_route": "/products",
                    "selector": '[data-testid="sort-dropdown"]',
                    "label": "Sort By",
                    "options": [
                        {"value": "featured", "label": "Featured", "disabled": False},
                        {"value": "price_asc", "label": "Price: Low to High", "disabled": False},
                    ],
                }
            ],
        },
        "api_inventory": {
            "endpoints": [
                {"method": "GET", "path": "/api/products", "verification_status": "verified_live", "auth_required": False},
            ]
        },
        "selector_inventory": {"unmatched": [], "source_to_dom_links": []},
    }


def _build_large_analysis() -> dict:
    routes = []
    components = []
    elements = []
    apis = []
    features = [
        {"name": "Search, Filtering & Sorting", "status": "confirmed", "confidence": 0.95, "related_routes": ["/products"], "related_components": ["ProductsPage"], "related_db_models": ["Product"]},
        {"name": "Product Catalog", "status": "inferred", "confidence": 0.55, "related_routes": ["/catalog"], "related_components": ["CatalogPage"], "related_db_models": ["Product"]},
        {"name": "Admin Inventory Panel", "status": "inferred", "confidence": 0.45, "related_routes": ["/admin/inventory"], "related_components": ["AdminInventoryPage"], "related_db_models": ["AuditLog"]},
    ]
    for i in range(120):
        rt = f"/route-{i}"
        routes.append({"route": rt, "accessibility_status": "explored", "http_status": 200, "connected_components": [f"Comp{i}"]})
        components.append({"name": f"Comp{i}", "source_file": f"src/components/Comp{i}.jsx", "routes": [rt], "parent_components": [], "child_components": [], "live_element_count": 2})
        elements.append({
            "page_route": rt,
            "tag": "button",
            "role": "button",
            "accessible_name": f"Button {i}",
            "primary_selector": f'[data-testid="btn-{i}"]',
            "primary_match_count": 1,
            "global_match_count": 1,
            "confidence": 0.92,
            "source_component": f"Comp{i}",
        })
        apis.append({"method": "GET", "path": f"/api/resource-{i}", "verification_status": "source_only_not_tested", "auth_required": False})

    # Add high-priority target storefront routes & scoped high-confidence controls
    routes.append({"route": "/products", "accessibility_status": "explored", "http_status": 200, "connected_components": ["ProductsPage", "ProductCard"]})
    routes.append({"route": "/admin/settings", "accessibility_status": "auth_required", "http_status": 401, "connected_components": ["AdminSettingsPage"]})
    components.append({"name": "ProductsPage", "source_file": "src/pages/ProductsPage.jsx", "routes": ["/products"], "parent_components": [], "child_components": [{"name": "ProductCard"}], "live_element_count": 5})
    components.append({"name": "AdminSettingsPage", "source_file": "src/pages/AdminSettingsPage.jsx", "routes": ["/admin/settings"], "parent_components": [], "child_components": [], "live_element_count": 2})

    # High-confidence scoped selector and unique selector on /products
    elements.extend([
        {
            "page_route": "/products",
            "tag": "input",
            "role": "textbox",
            "accessible_name": "Search products",
            "primary_selector": '[data-testid="product-search"]',
            "primary_match_count": 1,
            "global_match_count": 1,
            "confidence": 0.96,
            "source_component": "ProductsPage",
        },
        {
            "page_route": "/products",
            "tag": "button",
            "role": "button",
            "accessible_name": "Add to Cart",
            "primary_selector": '[data-testid="product-card-1"] [data-testid="add-to-cart"]',
            "primary_match_count": 1,
            "global_match_count": 12,
            "is_scoped_unique": True,
            "confidence": 0.90,
            "source_component": "ProductCard",
            "parent_context": {"parent_heading": "Wireless Headphones", "parent_selector": '[data-testid="product-card-1"]'},
        },
        {
            "page_route": "/products",
            "tag": "button",
            "role": "button",
            "accessible_name": "Generic Ambiguous Filter",
            "primary_selector": ".filter-chip",
            "primary_match_count": 8,
            "global_match_count": 8,
            "ambiguous": True,
            "confidence": 0.42,
            "source_component": "ProductsPage",
        },
        {
            "page_route": "/admin/settings",
            "tag": "button",
            "role": "button",
            "accessible_name": "Purge All Data",
            "primary_selector": '[data-testid="admin-purge-btn"]',
            "primary_match_count": 1,
            "global_match_count": 1,
            "confidence": 0.95,
            "source_component": "AdminSettingsPage",
        },
    ])
    apis.extend([
        {"method": "GET", "path": "/api/products", "verification_status": "verified_live", "auth_required": False},
        {"method": "POST", "path": "/api/admin/purge", "verification_status": "auth_required", "auth_required": True},
    ])

    return {
        "overview": {"framework_summary": "React + Vite + Express + Prisma"},
        "match_validation": {"match_status": "strong_match"},
        "pages_and_routes": {"combined": routes},
        "components": components,
        "features_and_functionality": {"features": features},
        "ui_element_inventory": {
            "live_elements": elements,
            "select_controls": [
                {
                    "page_route": "/products",
                    "selector": '[data-testid="sort-dropdown"]',
                    "label": "Sort By",
                    "options": [
                        {"value": "featured", "label": "Featured", "disabled": False},
                        {"value": "price_asc", "label": "Price: Low to High", "disabled": False},
                    ],
                }
            ],
        },
        "api_inventory": {"endpoints": apis},
        "selector_inventory": {"unmatched": [], "source_to_dom_links": []},
    }


def test_small_project_context_fits_budget_without_exclusion():
    small = _build_small_analysis()
    out = assemble_budgeted_generation_context(
        system_prompt=ai_service._PLAN_SYSTEM_PROMPT,
        user_template=ai_service._PLAN_USER_TEMPLATE,
        response_schema=ai_service._GROQ_TEST_PLAN_JSON_SCHEMA,
        target_url="http://localhost:5175",
        framework="React + Express",
        requirements="Test product search and sorting",
        project_description="E-commerce storefront",
        analysis_data=small,
    )
    rep = out["token_budget_report"]
    assert rep["within_budget"] is True
    assert rep["estimated_total_input_tokens"] <= HARD_INPUT_TOKEN_CEILING
    assert rep["budget_reached"] is False
    assert '[data-testid="search-input"]' in out["generation_context"]
    assert '[data-testid="sort-dropdown"]' in out["generation_context"]


def test_large_project_and_huge_dom_stay_under_budget_preserve_instructions_and_high_confidence_selectors():
    large = _build_large_analysis()

    # Simulate a huge unbudgeted DOM inspection (8500+ chars across unrelated elements)
    huge_dom_elements = [
        {"route": "/", "selector": f'[data-testid="misc-widget-{i}"]', "role": "link", "label": f"Misc Widget {i}"}
        for i in range(140)
    ]
    huge_dom_elements.append({
        "route": "/products",
        "selector": '[data-testid="sort-dropdown"]',
        "role": "combobox",
        "label": "Sort By",
    })
    huge_dom = DOMInspectionResult(
        inspected=True,
        resolved_url="http://localhost:5175/",
        visited_urls=["http://localhost:5175/", "http://localhost:5175/products"],
        testids=[f"misc-widget-{i}" for i in range(140)] + ["sort-dropdown", "product-search"],
        elements=huge_dom_elements,
        select_controls=[{
            "route": "/products",
            "selector": '[data-testid="sort-dropdown"]',
            "label": "Sort By",
            "options": [
                {"value": "featured", "label": "Featured", "selected": True, "disabled": False},
                {"value": "price_asc", "label": "Price: Low to High", "selected": False, "disabled": False},
            ],
        }],
        dom_summary="LIVE DOM PLACEHOLDER " + ("X" * 8800),
    )

    requirements = "Test product search, sorting by price_asc, and scoped Add to Cart button on /products"
    out = assemble_budgeted_generation_context(
        system_prompt=ai_service._PLAN_SYSTEM_PROMPT,
        user_template=ai_service._PLAN_USER_TEMPLATE,
        response_schema=ai_service._GROQ_TEST_PLAN_JSON_SCHEMA,
        target_url="http://localhost:5175",
        framework="React + Express",
        requirements=requirements,
        project_description="Large multi-module storefront",
        dom_result=huge_dom,
        analysis_data=large,
    )
    rep = out["token_budget_report"]
    ctx = out["generation_context"]

    # Budget strictly enforced under 6500 ceiling (targeted at ~6200, well below 8000 TPM)
    assert rep["within_budget"] is True
    assert rep["estimated_total_input_tokens"] <= HARD_INPUT_TOKEN_CEILING
    assert rep["estimated_total_input_tokens"] <= DEFAULT_TOTAL_INPUT_TOKEN_BUDGET + 100
    assert rep["budget_reached"] is True or rep["context_items_excluded"]["routes"] > 0

    # Requirement-specific selectors & confirmed features preserved; unrelated admin noise excluded
    assert '[data-testid="product-search"]' in ctx
    assert '[data-testid="product-card-1"] [data-testid="add-to-cart"]' in ctx
    assert '[data-testid="sort-dropdown"]' in ctx
    assert "price_asc" in ctx
    assert '[data-testid="admin-purge-btn"]' not in ctx
    assert "/api/admin/purge" not in ctx
    assert "... [trimmed" not in ctx

    # Ensure critical system instructions, JSON schema, and user requirements are 100% preserved untouched
    full_user_prompt = ai_service._PLAN_USER_TEMPLATE.format(
        target_url="http://localhost:5175",
        framework="React + Express",
        requirements=requirements,
        context=ctx,
    )
    assert requirements in full_user_prompt
    assert "CRITICAL RULES:" in ai_service._PLAN_SYSTEM_PROMPT
    assert len(json.dumps(ai_service._GROQ_TEST_PLAN_JSON_SCHEMA)) > 2000


def test_confirmed_features_preferred_over_inferred():
    large = _build_large_analysis()
    intel = select_relevant_project_intelligence(
        large,
        "Test product catalog sorting and search filtering",
        token_budget=1500,
    )
    matched_feats = intel["selection_summary"]["matched_features"]
    assert matched_feats[0] == "Search, Filtering & Sorting"
    assert intel["selection_summary"]["ai_calls_used"] == 0


@pytest_asyncio.fixture
async def budget_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with session_factory() as session:
        yield session
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.mark.asyncio
async def test_single_groq_call_records_token_budget_and_provider_usage(budget_db, tmp_path, monkeypatch):
    from httpx import ASGITransport, AsyncClient
    from app.api import test_plans as test_plans_api

    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setattr(settings, "AI_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_mocked_budget_test")
    monkeypatch.setattr(settings, "GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(settings, "AI_DOM_GROUNDING_ENABLED", True)

    user = User(
        email="budget_qa@example.com",
        username="budget_qa",
        hashed_password=get_password_hash("password123"),
        is_active=True,
    )
    budget_db.add(user)
    await budget_db.flush()

    project = Project(
        owner_id=user.id,
        name="Budget Storefront",
        project_type=ProjectType.LOCAL_URL,
        target_url="http://localhost:5175",
        framework="React + Express",
    )
    budget_db.add(project)
    await budget_db.flush()

    analysis = ProjectAnalysis(
        project_id=project.id,
        target_url="http://localhost:5175",
        status="completed",
        match_status="strong_match",
        match_confidence=98,
        analysis_data=_build_large_analysis(),
    )
    budget_db.add(analysis)
    await budget_db.commit()
    token = create_access_token({"sub": str(user.id)})

    async def override_get_db():
        yield budget_db

    app.dependency_overrides[get_db] = override_get_db

    monkeypatch.setattr(
        test_plans_api,
        "inspect_target_dom",
        lambda url: DOMInspectionResult(
            inspected=True,
            resolved_url=url,
            visited_urls=[url, f"{url}/products"],
            testids=["sort-dropdown", "product-search"],
            elements=[
                {"route": "/products", "selector": '[data-testid="sort-dropdown"]', "role": "combobox", "label": "Sort By"},
            ],
            select_controls=[{
                "route": "/products",
                "selector": '[data-testid="sort-dropdown"]',
                "label": "Sort By",
                "options": [{"value": "price_asc", "label": "Price: Low to High", "selected": False, "disabled": False}],
            }],
            dom_summary="LIVE DOM SUMMARY",
        ),
    )

    outbound_payloads = []
    valid_groq_body = {
        "choices": [{
            "finish_reason": "stop",
            "message": {
                "content": json.dumps({
                    "name": "Product Search & Sort",
                    "total_test_cases": 1,
                    "test_cases": [{
                        "id": "TC-001",
                        "name": "Search and sort products",
                        "description": "Search Headphones and sort ascending",
                        "category": "Catalog",
                        "priority": "high",
                        "test_type": "UI",
                        "preconditions": [],
                        "steps": ["1. Open /products", "2. Sort price_asc"],
                        "expected_result": "URL shows price_asc",
                        "selectors": ['[data-testid="sort-dropdown"]'],
                        "execution_metadata": {"estimated_duration_s": 8, "requires_auth": False},
                    }],
                    "steps": [{
                        "order": 1,
                        "title": "Select price_asc sort",
                        "test_case_id": "TC-001",
                        "description": "Choose Price Low to High",
                        "action_type": "select",
                        "selector": '[data-testid="sort-dropdown"]',
                        "value": "price_asc",
                        "assertion": None,
                        "timeout_ms": 30000,
                        "retry_count": 2,
                        "is_sensitive": False,
                    }],
                    "assumptions": [],
                    "warnings": [],
                    "execution_metadata": {"coverage_areas": ["UI"], "parallelizable": True},
                })
            },
        }],
        "usage": {"prompt_tokens": 3890, "completion_tokens": 310, "total_tokens": 4200},
    }

    orig_post = httpx.AsyncClient.post

    async def fake_post(self, url, *args, **kwargs):
        if "groq.com" in str(url):
            outbound_payloads.append(kwargs.get("json"))
            return httpx.Response(200, json=valid_groq_body)
        return await orig_post(self, url, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            with ai_service.track_ai_requests() as tracker:
                res = await client.post(
                    "/api/test-plans/generate",
                    json={"project_id": project.id, "requirements": "Test product search and sorting on /products"},
                    headers={"Authorization": f"Bearer {token}"},
                )
        assert res.status_code == 201, res.text
        assert tracker.outbound_requests == 1
        assert len(outbound_payloads) == 1

        req_payload = outbound_payloads[0]
        sent_tokens_est = (
            estimate_tokens(req_payload["messages"][0]["content"])
            + estimate_tokens(req_payload["messages"][1]["content"])
            + estimate_tokens(json.dumps(req_payload["response_format"]["json_schema"]["schema"]))
            + 80
        )
        assert sent_tokens_est <= HARD_INPUT_TOKEN_CEILING

        meta = res.json()["execution_metadata"]
        assert meta["api_calls_made"] == 1
        assert meta["project_intelligence_used"] is True
        tb = meta["token_budget_report"]
        assert tb["within_budget"] is True
        assert tb["estimated_total_input_tokens"] <= HARD_INPUT_TOKEN_CEILING
        assert tb["provider_reported_usage"]["prompt_tokens"] == 3890
        assert tb["context_items_included"]["elements"] >= 1
        assert tb["context_items_excluded"]["routes"] >= 100
    finally:
        app.dependency_overrides.clear()

import json
import os
import shutil
import subprocess
import tempfile

import httpx
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.auth import get_password_hash, create_access_token
from app.database import get_db, Base
from app.main import app
from app.models import User, Project, StepResult, StepStatus, RunStatus, FailureKind
from app.services import ai_service
from app.services.ai_service import track_ai_requests
from app.services.playwright_connectivity import (
    DOMInspectionResult,
    verify_selectors_against_dom,
)
from app.services.result_mapper import map_playwright_results
from app.services.test_generator import (
    extract_step_scenario_mapping,
    generate_playwright_test,
)
from app.workers.tasks import _resolve_playwright_runner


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
async def client(test_db):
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
        email="locator_qa@example.com",
        username="locator_qa",
        hashed_password=get_password_hash("password123"),
        is_active=True,
    )
    test_db.add(user)
    await test_db.flush()
    project = Project(
        owner_id=user.id,
        name="Locator Grounding Project",
        project_type="url",
        target_url="http://localhost:5175",
        framework="React + Vite",
        description="Storefront E2E suite",
    )
    test_db.add(project)
    await test_db.commit()
    token = create_access_token({"sub": str(user.id)})
    return user, project, {"Authorization": f"Bearer {token}"}


def test_verify_selectors_against_dom_valid_missing_and_role_alternatives():
    """Verify valid data-testid and role selectors pass verification while missing data-testid selectors are flagged."""
    dom_result = DOMInspectionResult(
        inspected=True,
        resolved_url="http://localhost:5175/",
        visited_urls=["http://localhost:5175/", "http://localhost:5175/products"],
        testids=["category-card-electronics", "nav-search-input", "hero-shop-now"],
        elements=[
            {"route": "/", "selector": "[data-testid='category-card-electronics']", "role": "link", "label": "Electronics"},
            {"route": "/", "selector": "role=link[name=\"Browse Electronics\"]", "role": "link", "label": "Browse Electronics"},
            {"route": "/products", "selector": "[data-testid='nav-search-input']", "role": "textbox", "label": "Search products"},
        ],
    )

    verification = verify_selectors_against_dom(
        dom_result,
        [
            "[data-testid='category-card-electronics']",
            "role=link[name=\"Browse Electronics\"]",
            "[data-testid='category-link-1']",
        ],
    )

    assert verification["verified"] is True
    assert verification["matched_count"] == 2
    assert verification["unmatched_testid_selectors"] == ["[data-testid='category-link-1']"]


@pytest.mark.asyncio
async def test_dom_grounding_injected_into_single_groq_call_and_flags_unverified_testid(
    client, auth_project, tmp_path, monkeypatch
):
    """Verify DOM inspection enriches prompt context (1 AI call) and records selector verification diagnostics."""
    from app.config import settings
    from app.api import test_plans as test_plans_api

    monkeypatch.setattr(settings, "AI_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_mocked_unit_key")
    monkeypatch.setattr(settings, "AI_DOM_GROUNDING_ENABLED", True)
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))

    fake_dom = DOMInspectionResult(
        inspected=True,
        resolved_url="http://localhost:5175/",
        visited_urls=["http://localhost:5175/"],
        testids=["category-card-electronics", "nav-search-input"],
        elements=[
            {"route": "/", "selector": "[data-testid='category-card-electronics']", "role": "link", "label": "Electronics"},
            {"route": "/", "selector": "role=link[name=\"Browse Electronics\"]", "role": "link", "label": "Browse Electronics"},
        ],
        dom_summary=(
            "LIVE TARGET DOM INVENTORY (inspected routes: http://localhost:5175/)\n"
            "Verified data-testid values (2): category-card-electronics, nav-search-input"
        ),
    )
    monkeypatch.setattr(test_plans_api, "inspect_target_dom", lambda url: fake_dom)

    captured_prompts = []
    plan_payload = json.dumps(
        {
            "name": "Grounded Storefront Plan",
            "total_test_cases": 2,
            "test_cases": [
                {
                    "id": "TC-001",
                    "name": "Electronics category link",
                    "description": "Click valid category card",
                    "category": "Catalog",
                    "priority": "high",
                    "test_type": "UI",
                    "preconditions": [],
                    "steps": ["1"],
                    "expected_result": "Category page loads",
                    "selectors": ["[data-testid='category-card-electronics']"],
                    "execution_metadata": {"estimated_duration_s": 5, "requires_auth": False},
                },
                {
                    "id": "TC-002",
                    "name": "Unverified testid check",
                    "description": "Tests flagging invented testid",
                    "category": "Catalog",
                    "priority": "medium",
                    "test_type": "UI",
                    "preconditions": [],
                    "steps": ["2"],
                    "expected_result": "Element visible",
                    "selectors": ["[data-testid='category-link-1']"],
                    "execution_metadata": {"estimated_duration_s": 5, "requires_auth": False},
                },
            ],
            "steps": [
                {
                    "order": 1,
                    "title": "Click electronics category card",
                    "test_case_id": "TC-001",
                    "description": None,
                    "action_type": "click",
                    "selector": "[data-testid='category-card-electronics']",
                    "value": None,
                    "assertion": None,
                    "timeout_ms": 10000,
                    "retry_count": 2,
                    "is_sensitive": False,
                },
                {
                    "order": 2,
                    "title": "Check unverified category-link-1",
                    "test_case_id": "TC-002",
                    "description": None,
                    "action_type": "assert_visible",
                    "selector": "[data-testid='category-link-1']",
                    "value": None,
                    "assertion": None,
                    "timeout_ms": 10000,
                    "retry_count": 2,
                    "is_sensitive": False,
                },
            ],
            "assumptions": [],
            "warnings": [],
            "execution_metadata": {"coverage_areas": ["UI"], "parallelizable": False},
        }
    )

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, json=None):
            captured_prompts.append(json["messages"][1]["content"])
            return httpx.Response(
                200,
                json={"choices": [{"finish_reason": "stop", "message": {"content": plan_payload}}]},
            )

    monkeypatch.setattr(ai_service.httpx, "AsyncClient", FakeAsyncClient)

    _, project, headers = auth_project
    with track_ai_requests() as tracker:
        resp = await client.post(
            "/api/test-plans/generate",
            json={"project_id": project.id, "requirements": "Verify category navigation and filters"},
            headers=headers,
        )

    assert resp.status_code == 201, resp.text
    assert tracker.outbound_requests == 1
    assert len(captured_prompts) == 1
    assert "Verified data-testid values (2): category-card-electronics, nav-search-input" in captured_prompts[0]

    body = resp.json()
    sel_ver = body["execution_metadata"]["selector_verification"]
    assert sel_ver["matched_count"] == 1
    assert sel_ver["unmatched_testid_selectors"] == ["[data-testid='category-link-1']"]
    assert any("category-link-1" in w for w in body["ai_warnings"])

    # Verify generated Playwright spec isolates TC-001 and TC-002 into separate test() blocks
    code_resp = await client.post(f"/api/test-plans/{body['id']}/generate-code", headers=headers)
    assert code_resp.status_code == 201
    code = code_resp.json()["content"]
    assert 'test("TC-001: Electronics category link"' in code
    assert 'test("TC-002: Unverified testid check"' in code


def test_real_playwright_independent_scenarios_continue_while_dependent_steps_skip():
    """
    Execute a real Playwright spec with 3 scenarios:
    - TC-001 (Step 1): valid data-testid + role locator -> PASSES
    - TC-002 (Steps 2-3): Step 2 fails on missing [data-testid='category-link-1'], Step 3 depends on Step 2 -> Step 2 FAILS, Step 3 SKIPS with reason
    - TC-003 (Steps 4-5): accessible role locator + text assertion -> CONTINUES & PASSES despite TC-002 failure!
    """
    node_exe, cli_path, node_modules_dir = _resolve_playwright_runner()

    from urllib.parse import quote
    html_body = (
        "<div id='app'>"
        "<a href='#cat' data-testid='category-card-electronics'>Electronics</a>"
        "<button type='button'>Explore Catalog</button>"
        "<div id='status'>Catalog Ready</div>"
        "</div>"
    )
    html_page = "data:text/html," + quote(html_body)

    steps_def = [
        {
            "order": 1,
            "test_case_id": "TC-001",
            "test_case_name": "Valid data-testid scenario",
            "title": "Verify existing category card",
            "action_type": "assert_visible",
            "selector": "[data-testid='category-card-electronics']",
            "timeout_ms": 3000,
        },
        {
            "order": 2,
            "test_case_id": "TC-002",
            "test_case_name": "Missing locator scenario",
            "title": "Fail on missing category-link-1",
            "action_type": "click",
            "selector": "[data-testid='category-link-1']",
            "timeout_ms": 800,
        },
        {
            "order": 3,
            "test_case_id": "TC-002",
            "test_case_name": "Missing locator scenario",
            "title": "Dependent step after missing locator",
            "action_type": "assert_text",
            "selector": "#status",
            "assertion": "Catalog Ready",
            "timeout_ms": 2000,
        },
        {
            "order": 4,
            "test_case_id": "TC-003",
            "test_case_name": "Accessible role locator scenario",
            "title": "Verify Explore Catalog button by role",
            "action_type": "click",
            "selector": 'role=button[name="Explore Catalog"]',
            "timeout_ms": 3000,
        },
        {
            "order": 5,
            "test_case_id": "TC-003",
            "test_case_name": "Accessible role locator scenario",
            "title": "Verify status text after button click",
            "action_type": "assert_text",
            "selector": "#status",
            "assertion": "Catalog Ready",
            "timeout_ms": 3000,
        },
    ]

    test_code = generate_playwright_test(
        "Multi-Scenario Isolation Suite",
        steps_def,
        total_timeout_ms=30000,
        default_start_url=html_page,
    )

    assert test_code.count("test(\"TC-") == 3

    step_results = [
        StepResult(
            id=f"sr-{s['order']}",
            run_id="run-multi-1",
            order=s["order"],
            title=s["title"],
            status=StepStatus.PENDING,
        )
        for s in steps_def
    ]
    step_scenario_map = {
        s["order"]: f"{s['test_case_id']}: {s['test_case_name']}"
        for s in steps_def
    }

    tmp_dir = tempfile.mkdtemp(prefix="ts_multi_scen_")
    try:
        with open(os.path.join(tmp_dir, "playwright.config.js"), "w", encoding="utf-8") as f:
            f.write("""const { defineConfig } = require('@playwright/test');
module.exports = defineConfig({
  testDir: '.',
  timeout: 10000,
  use: { headless: true },
  reporter: [['json', { outputFile: 'results.json' }]],
});""")
        with open(os.path.join(tmp_dir, "test.spec.js"), "w", encoding="utf-8") as f:
            f.write(test_code)

        proc_env = {**os.environ, "NODE_PATH": node_modules_dir, "CI": "1"}
        if proc_env.get("PLAYWRIGHT_BROWSERS_PATH") == "0":
            del proc_env["PLAYWRIGHT_BROWSERS_PATH"]

        proc = subprocess.run(
            [node_exe, cli_path, "test", "--config", "playwright.config.js", "test.spec.js"],
            cwd=tmp_dir,
            capture_output=True,
            text=True,
            env=proc_env,
        )

        assert proc.returncode != 0
        with open(os.path.join(tmp_dir, "results.json"), encoding="utf-8") as f:
            pw_results = json.load(f)

        summary = map_playwright_results(
            step_results,
            pw_results,
            proc.returncode,
            proc.stderr,
            proc.stdout,
            step_scenario_map=step_scenario_map,
        )

        assert summary.run_status == RunStatus.FAILED
        assert summary.passed_count == 3
        assert summary.failed_count == 1
        assert summary.skipped_count == 1

        # TC-001 passed
        assert step_results[0].status == StepStatus.PASSED

        # TC-002 Step 2 failed honestly; Step 3 skipped with clear prerequisite reason
        assert step_results[1].status == StepStatus.FAILED
        assert "category-link-1" in step_results[1].error_message
        assert step_results[1].failure_kind in (FailureKind.ASSERTION, FailureKind.LOCATOR, FailureKind.TIMEOUT)

        assert step_results[2].status == StepStatus.SKIPPED
        assert step_results[2].error_message is None
        assert step_results[2].logs and "prerequisite step 2" in step_results[2].logs[0].lower()

        # TC-003 continued independently and passed!
        assert step_results[3].status == StepStatus.PASSED
        assert step_results[4].status == StepStatus.PASSED
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def test_extract_step_scenario_mapping_reconstructs_legacy_plan_metadata():
    """Verify legacy test_cases[].steps metadata reconstructs scenario boundaries without DB migration."""
    meta = {
        "test_cases": [
            {"id": "TC-001", "name": "Home", "steps": ["1"]},
            {"id": "TC-002", "name": "Category", "steps": ["2", "3"]},
        ]
    }
    mapping = extract_step_scenario_mapping(meta)
    assert mapping == {
        1: {"id": "TC-001", "name": "Home"},
        2: {"id": "TC-002", "name": "Category"},
        3: {"id": "TC-002", "name": "Category"},
    }


def _serve_html_temp(html_body: str):
    """Start an ephemeral localhost HTTP server returning html_body and return (server, url)."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    encoded = html_body.encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, fmt, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}/"


@pytest.mark.parametrize("extra_elements", [10, 85])
def test_inspect_target_dom_captures_all_selects_and_dynamic_options_regardless_of_page_size(extra_elements):
    """
    Verify inspect_target_dom captures multiple <select> controls (under 45 AND over 45 prior elements),
    disabled options, selected state, and dynamically populated async options cleanly.
    """
    from app.services.playwright_connectivity import inspect_target_dom

    cards_html = "".join(
        f"<button data-testid='item-btn-{i}'>Item {i}</button>"
        for i in range(extra_elements)
    )
    html = f"""<!doctype html>
    <html><body>
      {cards_html}
      <label for="cat-sel">Category</label>
      <select id="cat-sel" data-testid="category-filter"></select>
      <label for="sort-sel">Sort By</label>
      <select id="sort-sel" data-testid="sort-dropdown">
        <option value="featured" selected>Featured</option>
        <option value="price_asc">Price: Low to High</option>
        <option value="archived_sort" disabled>Archived Sort</option>
      </select>
      <script>
        setTimeout(() => {{
          const c = document.getElementById('cat-sel');
          c.innerHTML = '<option value="All" selected>All Categories</option><option value="electronics">Electronics</option>';
        }}, 120);
      </script>
    </body></html>"""

    srv, url = _serve_html_temp(html)
    try:
        dom = inspect_target_dom(url, max_nav_routes=0)
    finally:
        srv.shutdown()
        srv.server_close()

    assert dom.inspected is True, dom.error
    assert len(dom.select_controls) == 2
    by_sel = {sc["selector"]: sc for sc in dom.select_controls}
    assert "[data-testid='category-filter']" in by_sel
    assert "[data-testid='sort-dropdown']" in by_sel

    cat_opts = {o["value"]: o for o in by_sel["[data-testid='category-filter']"]["options"]}
    assert "electronics" in cat_opts
    assert cat_opts["electronics"]["label"] == "Electronics"

    sort_opts = {o["value"]: o for o in by_sel["[data-testid='sort-dropdown']"]["options"]}
    assert sort_opts["featured"]["selected"] is True
    assert sort_opts["price_asc"]["label"] == "Price: Low to High"
    assert sort_opts["archived_sort"]["disabled"] is True
    assert "FORM <select> CONTROLS" in dom.dom_summary
    assert "price_asc" in dom.dom_summary


def test_verify_select_options_distinguishes_value_label_disabled_and_missing():
    """Verify option verification checks exact values vs labels, disabled options, and missing values."""
    dom_result = DOMInspectionResult(
        inspected=True,
        resolved_url="http://localhost:5175/products",
        visited_urls=["http://localhost:5175/products"],
        testids=["sort-dropdown"],
        select_controls=[
            {
                "route": "/products",
                "selector": "[data-testid='sort-dropdown']",
                "label": "Sort By",
                "disabled": False,
                "options": [
                    {"value": "featured", "label": "Featured", "selected": True, "disabled": False},
                    {"value": "price_asc", "label": "Price: Low to High", "selected": False, "disabled": False},
                    {"value": "legacy", "label": "Legacy", "selected": False, "disabled": True},
                ],
            }
        ],
    )

    check = verify_selectors_against_dom(
        dom_result,
        ["[data-testid='sort-dropdown']"],
        select_steps=[
            {"order": 1, "selector": "[data-testid='sort-dropdown']", "value": "price_asc"},
            {"order": 2, "selector": "[data-testid='sort-dropdown']", "value": "Price: Low to High"},
            {"order": 3, "selector": "[data-testid='sort-dropdown']", "value": "legacy"},
            {"order": 4, "selector": "[data-testid='sort-dropdown']", "value": "nonexistent_opt"},
        ],
    )

    assert check["matched_select_options"] == [
        {"order": 1, "selector": "[data-testid='sort-dropdown']", "value": "price_asc"}
    ]
    reasons = {m["order"]: m["reason"] for m in check["missing_select_options"]}
    assert reasons == {
        2: "used_label_instead_of_value",
        3: "option_disabled",
        4: "option_not_found",
    }
    assert check["missing_select_options"][0]["suggested_value"] == "price_asc"


def test_real_playwright_select_waits_for_dynamic_option_value_and_fails_clearly_on_missing():
    """
    Execute real Playwright select steps:
    - TC-001: selects dynamic option by exact value ('price_asc') and asserts updated sorted text
    - TC-002: fails clearly with Available options when value is missing/label-only
    """
    node_exe, cli_path, node_modules_dir = _resolve_playwright_runner()
    html = """<!doctype html>
    <html><body>
      <select id="sort-dd" data-testid="sort-dropdown">
        <option value="featured" selected>Featured</option>
      </select>
      <div id="order-state">featured</div>
      <script>
        const dd = document.getElementById('sort-dd');
        const st = document.getElementById('order-state');
        dd.addEventListener('change', () => { st.textContent = dd.value; });
        setTimeout(() => {
          const opt = document.createElement('option');
          opt.value = 'price_asc';
          opt.textContent = 'Price: Low to High';
          dd.appendChild(opt);
        }, 180);
      </script>
    </body></html>"""

    srv, url = _serve_html_temp(html)
    steps_def = [
        {
            "order": 1,
            "test_case_id": "TC-001",
            "test_case_name": "Dynamic sort by value",
            "title": "Navigate to catalog",
            "action_type": "navigate",
            "value": url,
            "timeout_ms": 5000,
        },
        {
            "order": 2,
            "test_case_id": "TC-001",
            "test_case_name": "Dynamic sort by value",
            "title": "Select price_asc option value",
            "action_type": "select",
            "selector": "[data-testid='sort-dropdown']",
            "value": "price_asc",
            "timeout_ms": 4000,
        },
        {
            "order": 3,
            "test_case_id": "TC-001",
            "test_case_name": "Dynamic sort by value",
            "title": "Verify sort state changed",
            "action_type": "assert_text",
            "selector": "#order-state",
            "assertion": "price_asc",
            "timeout_ms": 3000,
        },
        {
            "order": 4,
            "test_case_id": "TC-002",
            "test_case_name": "Invalid option fails clearly",
            "title": "Attempt nonexistent option value",
            "action_type": "select",
            "selector": "[data-testid='sort-dropdown']",
            "value": "missing_sort_val",
            "timeout_ms": 1200,
        },
    ]
    test_code = generate_playwright_test(
        "Select Option Real Verification",
        steps_def,
        total_timeout_ms=30000,
        default_start_url=url,
    )
    step_results = [
        StepResult(id=f"sr-{s['order']}", run_id="sel-real-1", order=s["order"], title=s["title"], status=StepStatus.PENDING)
        for s in steps_def
    ]
    scen_map = {s["order"]: f"{s['test_case_id']}: {s['test_case_name']}" for s in steps_def}

    tmp_dir = tempfile.mkdtemp(prefix="ts_sel_real_")
    try:
        with open(os.path.join(tmp_dir, "playwright.config.js"), "w", encoding="utf-8") as f:
            f.write("""const { defineConfig } = require('@playwright/test');
module.exports = defineConfig({
  testDir: '.',
  timeout: 10000,
  use: { headless: true },
  reporter: [['json', { outputFile: 'results.json' }]],
});""")
        with open(os.path.join(tmp_dir, "test.spec.js"), "w", encoding="utf-8") as f:
            f.write(test_code)

        env = {**os.environ, "NODE_PATH": node_modules_dir, "CI": "1"}
        if env.get("PLAYWRIGHT_BROWSERS_PATH") == "0":
            del env["PLAYWRIGHT_BROWSERS_PATH"]
        proc = subprocess.run(
            [node_exe, cli_path, "test", "--config", "playwright.config.js", "test.spec.js"],
            cwd=tmp_dir, capture_output=True, text=True, env=env,
        )
        with open(os.path.join(tmp_dir, "results.json"), encoding="utf-8") as f:
            pw_results = json.load(f)

        summary = map_playwright_results(
            step_results, pw_results, proc.returncode, proc.stderr, proc.stdout, step_scenario_map=scen_map
        )
        assert summary.passed_count == 3
        assert summary.failed_count == 1
        assert summary.skipped_count == 0
        assert step_results[0].status == StepStatus.PASSED
        assert step_results[1].status == StepStatus.PASSED
        assert step_results[2].status == StepStatus.PASSED
        assert step_results[3].status == StepStatus.FAILED
        assert "Available options:" in step_results[3].error_message
        assert "price_asc" in step_results[3].error_message
    finally:
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(tmp_dir, ignore_errors=True)

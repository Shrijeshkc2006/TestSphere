import json
import zipfile
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.auth import create_access_token, get_password_hash
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import ProjectAnalysis, User
from app.services.project_analysis_report import generate_and_save_analysis_reports
from app.services.project_analyzer import run_local_project_analysis
from app.services.project_matcher import validate_zip_url_match
from app.services.project_static_analyzer import analyze_source_directory
from app.services.upload_service import process_upload, safe_extract_archive


def _make_zip(dest: Path, files: dict[str, bytes | str]) -> Path:
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for arcname, content in files.items():
            data = content.encode("utf-8") if isinstance(content, str) else content
            zf.writestr(arcname, data)
    return dest


@pytest_asyncio.fixture
async def phase1_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with session_factory() as session:
        yield session

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def phase1_client(phase1_db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "")

    async def override_get_db():
        yield phase1_db

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def owner_user(phase1_db):
    user = User(
        email="phase1_owner@example.com",
        username="phase1_owner",
        hashed_password=get_password_hash("secret123"),
        is_active=True,
    )
    phase1_db.add(user)
    await phase1_db.flush()
    return user, create_access_token({"sub": str(user.id)})


@pytest_asyncio.fixture
async def other_user(phase1_db):
    user = User(
        email="phase1_other@example.com",
        username="phase1_other",
        hashed_password=get_password_hash("secret123"),
        is_active=True,
    )
    phase1_db.add(user)
    await phase1_db.flush()
    return user, create_access_token({"sub": str(user.id)})


def _sample_fullstack_files(nested_prefix: str = "shop-app/") -> dict[str, str]:
    p = nested_prefix
    return {
        f"{p}package.json": json.dumps({
            "name": "shopsphere-demo",
            "version": "1.0.0",
            "scripts": {"dev": "vite", "build": "vite build"},
        }),
        f"{p}frontend/package.json": json.dumps({
            "name": "shopsphere-frontend",
            "dependencies": {
                "react": "^18.2.0",
                "react-router-dom": "^6.22.0",
                "axios": "^1.6.0",
            },
            "devDependencies": {"vite": "^5.1.0", "@playwright/test": "^1.42.0"},
        }),
        f"{p}frontend/index.html": "<!doctype html><html><head><title>ShopSphere Storefront</title></head><body><div id='root'></div></body></html>",
        f"{p}frontend/src/main.jsx": "import App from './App'; export default function boot() {}",
        f"{p}frontend/src/App.jsx": """
            import { Routes, Route } from 'react-router-dom';
            export default function App() {
              return (
                <Routes>
                  <Route path="/" element={<HomePage />} />
                  <Route path="/products" element={<ProductsPage />} />
                  <Route path="/products/:id" element={<ProductDetailPage />} />
                  <Route path="/cart" element={<CartPage />} />
                </Routes>
              );
            }
        """,
        f"{p}frontend/src/components/ProductCard.jsx": """
            import { Link } from 'react-router-dom';
            export function ProductCard({ product }) {
              return (
                <article data-testid={`product-card-${product.id}`}>
                  <h3>{product.name}</h3>
                  <Link to="/products">Browse</Link>
                  <button data-testid="add-to-cart-btn">Add to Cart</button>
                </article>
              );
            }
        """,
        f"{p}frontend/src/pages/ProductsPage.jsx": """
            export default function ProductsPage() {
              fetch('/api/products');
              return (
                <div>
                  <input data-testid="search-input" placeholder="Search products..." />
                  <select data-testid="sort-dropdown"></select>
                </div>
              );
            }
        """,
        f"{p}backend/requirements.txt": "fastapi==0.111.0\nsqlalchemy==2.0.30\npytest==8.2.0\n",
        f"{p}backend/app/main.py": """
            from fastapi import FastAPI, APIRouter
            app = FastAPI()
            router = APIRouter(prefix="/api")
            @router.get("/products")
            def list_products():
                return []
            @router.post("/orders")
            def create_order():
                return {}
        """,
        f"{p}backend/app/models.py": """
            class Product(Base):
                __tablename__ = "products"
        """,
        f"{p}backend/.env.example": "DATABASE_URL=sqlite:///./app.db\nPORT=5000\n",
        f"{p}backend/.env": "JWT_SECRET=SUPER_SECRET_NEVER_EXPOSE_ME\nSTRIPE_KEY=sk_live_secret\n",
        f"{p}frontend/tests/e2e.spec.js": "test('smoke', () => {});",
    }


def _mock_live_matching_shopsphere() -> dict:
    return {
        "reachable": True,
        "original_url": "http://localhost:5175",
        "resolved_url": "http://localhost:5175",
        "execution_env": "windows",
        "http_status": 200,
        "pages": [
            {
                "requested_route": "/",
                "final_route": "/",
                "url": "http://localhost:5175/",
                "http_status": 200,
                "load_time_ms": 110,
                "title": "ShopSphere Storefront",
                "meta_description": "Shop products online",
                "headings": ["Featured Products"],
                "body_text_length": 420,
                "redirected": False,
                "auth_restricted": False,
                "elements": [
                    {
                        "tag": "input",
                        "role": "textbox",
                        "accessible_name": "Search products...",
                        "placeholder": "Search products...",
                        "data_testid": "search-input",
                        "visible": True,
                        "enabled": True,
                        "parent_context": None,
                        "selectors": [
                            {"selector": '[data-testid="search-input"]', "strategy": "data-testid", "match_count": 1, "is_unique": True}
                        ],
                        "primary_selector": '[data-testid="search-input"]',
                        "primary_match_count": 1,
                    },
                    {
                        "tag": "button",
                        "role": "button",
                        "accessible_name": "Add to Cart",
                        "text": "Add to Cart",
                        "data_testid": "add-to-cart-btn",
                        "visible": True,
                        "enabled": True,
                        "parent_context": {
                            "parent_tag": "article",
                            "parent_testid": "product-card-1",
                            "parent_selector": '[data-testid="product-card-1"]',
                            "parent_heading": "Wireless Headphones",
                            "surrounding_text": "Wireless Headphones $79 Add to Cart",
                        },
                        "selectors": [
                            {"selector": '[data-testid="product-card-1"] [data-testid="add-to-cart-btn"]', "strategy": "scoped-container", "match_count": 1, "is_unique": True},
                            {"selector": '[data-testid="add-to-cart-btn"]', "strategy": "data-testid", "match_count": 2, "is_unique": False},
                        ],
                        "primary_selector": '[data-testid="product-card-1"] [data-testid="add-to-cart-btn"]',
                        "primary_match_count": 1,
                    },
                ],
                "console_errors": [],
            },
            {
                "requested_route": "/products",
                "final_route": "/products",
                "url": "http://localhost:5175/products",
                "http_status": 200,
                "load_time_ms": 95,
                "title": "ShopSphere Storefront — Products",
                "headings": ["All Products"],
                "body_text_length": 500,
                "redirected": False,
                "auth_restricted": False,
                "elements": [
                    {
                        "tag": "select",
                        "role": "combobox",
                        "accessible_name": "Sort",
                        "data_testid": "sort-dropdown",
                        "visible": True,
                        "enabled": True,
                        "select_options": [
                            {"value": "default", "label": "Default", "selected": True, "disabled": False},
                            {"value": "price_asc", "label": "Price: Low to High", "selected": False, "disabled": False},
                        ],
                        "selectors": [
                            {"selector": '[data-testid="sort-dropdown"]', "strategy": "data-testid", "match_count": 1, "is_unique": True}
                        ],
                        "primary_selector": '[data-testid="sort-dropdown"]',
                        "primary_match_count": 1,
                    }
                ],
                "console_errors": [],
            },
        ],
        "discovered_links": ["/products", "/cart", "/products/1"],
        "observed_api_requests": [
            {"method": "GET", "path": "/api/products", "status": 200, "resource_type": "fetch"},
        ],
        "limitations": [],
    }


@pytest.mark.asyncio
async def test_zip_validation_rejects_empty_corrupt_traversal_and_redacts_env(tmp_path):
    # 1. Empty ZIP
    empty_zip = _make_zip(tmp_path / "empty.zip", {})
    res_empty = await process_upload(str(empty_zip), "empty.zip", empty_zip.stat().st_size)
    assert res_empty["validation_status"] == "invalid"
    assert any("empty" in err.lower() for err in res_empty["validation_errors"])

    # 2. Corrupted ZIP
    corrupt = tmp_path / "bad.zip"
    corrupt.write_bytes(b"not-a-zip-binary-payload")
    res_bad = await process_upload(str(corrupt), "bad.zip", corrupt.stat().st_size)
    assert res_bad["validation_status"] == "invalid"
    assert any("zip" in err.lower() for err in res_bad["validation_errors"])

    # 3. Executable-only unsupported ZIP
    exe_zip = _make_zip(tmp_path / "malware.zip", {"payload.exe": b"MZ...", "helper.dll": b"PE..."})
    res_exe = await process_upload(str(exe_zip), "malware.zip", exe_zip.stat().st_size)
    assert res_exe["validation_status"] == "invalid"

    # 4. Path traversal ZIP
    trav_zip = _make_zip(tmp_path / "trav.zip", {"../../outside.txt": "pwn", "index.html": "<title>ok</title>"})
    res_trav = await process_upload(str(trav_zip), "trav.zip", trav_zip.stat().st_size)
    assert res_trav["validation_status"] == "invalid"
    assert any("unsafe path" in err.lower() for err in res_trav["validation_errors"])

    # 5. Valid nested ZIP supports Python + React and never exposes secret .env values
    nested_zip = _make_zip(tmp_path / "valid.zip", _sample_fullstack_files("repo-main/"))
    res_valid = await process_upload(str(nested_zip), "valid.zip", nested_zip.stat().st_size)
    assert res_valid["validation_status"] == "valid"
    assert "React" in (res_valid["framework"] or "")
    assert "FastAPI" in (res_valid["framework"] or "")

    extract_dir = tmp_path / "inspect"
    extract_dir.mkdir()
    meta = safe_extract_archive(str(nested_zip), extract_dir)
    assert meta["valid"] is True
    assert "repo-main/backend/.env" in meta["redacted_env_files"]
    assert not any(p.name == ".env" for p in extract_dir.rglob("*"))

    static = analyze_source_directory(extract_dir, extraction_meta=meta)
    serialized = json.dumps(static)
    assert "SUPER_SECRET_NEVER_EXPOSE_ME" not in serialized
    assert "sk_live_secret" not in serialized
    assert static["project_name"] == "shopsphere-demo"
    assert any(r["path"] == "/products" for r in static["routes"])
    assert any(ep["path"] == "/api/products" and ep["method"] == "GET" for ep in static["api_endpoints"])
    assert any(m["name"] == "Product" for m in static["db_models"])
    assert "Playwright" in static["testing_frameworks"]
    assert "Pytest" in static["testing_frameworks"]


def test_matcher_strong_vs_mismatch_and_anti_auto_approve(tmp_path):
    extract_dir = tmp_path / "src"
    extract_dir.mkdir()
    zip_path = _make_zip(tmp_path / "shop.zip", _sample_fullstack_files(""))
    meta = safe_extract_archive(str(zip_path), extract_dir)
    static = analyze_source_directory(extract_dir, extraction_meta=meta)

    # Strong match against aligned live exploration
    strong = validate_zip_url_match(static, _mock_live_matching_shopsphere())
    assert strong["match_status"] == "strong_match"
    assert strong["approved"] is True
    assert strong["confidence"] >= 70
    assert len(strong["supporting_evidence"]) >= 3

    # Clear mismatch against completely different live web app
    unrelated_live = {
        "reachable": True,
        "pages": [{
            "requested_route": "/",
            "final_route": "/",
            "http_status": 200,
            "title": "InvoiceFlow Accounting Portal",
            "headings": ["Quarterly Ledger"],
            "body_text_length": 600,
            "elements": [
                {"tag": "button", "accessible_name": "Generate Invoice", "data_testid": "invoice-create-btn"},
            ],
        }],
        "discovered_links": ["/invoices", "/ledger", "/taxes"],
        "observed_api_requests": [
            {"method": "GET", "path": "/api/invoices", "status": 200},
        ],
    }
    mismatch = validate_zip_url_match(static, unrelated_live)
    assert mismatch["match_status"] in ("mismatch", "weak_match")
    assert mismatch["approved"] is False
    assert len(mismatch["conflicting_evidence"]) >= 2

    # Unreachable live site -> unable_to_determine, never approved
    unreachable = validate_zip_url_match(static, {"reachable": False, "error": "ECONNREFUSED"})
    assert unreachable["match_status"] == "unable_to_determine"
    assert unreachable["approved"] is False


@pytest.mark.asyncio
async def test_phase1_pipeline_zero_ai_calls_and_dom_mapping(tmp_path, monkeypatch):
    zip_path = _make_zip(tmp_path / "shop.zip", _sample_fullstack_files("ShopSphere/"))

    async def fake_explore(**kwargs):
        return _mock_live_matching_shopsphere()

    async def fail_if_ai_called(*args, **kwargs):
        raise AssertionError("Phase 1 local analysis must NOT invoke AI providers!")

    monkeypatch.setattr("app.services.project_analyzer.explore_live_app", fake_explore)
    monkeypatch.setattr("app.services.ai_service.generate_test_plan", fail_if_ai_called)

    report = await run_local_project_analysis(
        zip_path=str(zip_path),
        zip_filename="shop.zip",
        target_url="http://localhost:5175",
    )
    assert report["metadata"]["ai_calls_used"] == 0
    assert report["match_validation"]["match_status"] == "strong_match"
    # Verify parent container scoped selector and ambiguous selector fidelity
    selectors = report["selector_inventory"]["selectors"]
    scoped = next(s for s in selectors if s["strategy"] == "scoped-container")
    bare_ambig = next(s for s in selectors if s["selector"] == '[data-testid="add-to-cart-btn"]')
    assert scoped["is_unique"] is True
    assert scoped["parent_heading"] == "Wireless Headphones"
    assert scoped["source_component"] == "ProductCard"
    assert bare_ambig["is_unique"] is False
    assert bare_ambig["match_count"] == 2
    assert len(report["ui_element_inventory"]["select_controls"]) == 1
    assert report["ui_element_inventory"]["select_controls"][0]["options"][1]["value"] == "price_asc"


@pytest.mark.asyncio
async def test_phase1_api_endpoints_downloads_and_error_gates(
    phase1_client, phase1_db, owner_user, other_user, tmp_path, monkeypatch
):
    _, owner_token = owner_user
    _, other_token = other_user
    headers = {"Authorization": f"Bearer {owner_token}"}
    other_headers = {"Authorization": f"Bearer {other_token}"}

    # Build valid ShopSphere-like zip and upload via POST /api/uploads
    zip_path = _make_zip(tmp_path / "shopsphere.zip", _sample_fullstack_files("ShopSphere/"))
    with open(zip_path, "rb") as f:
        up_res = await phase1_client.post(
            "/api/uploads",
            files={"file": ("shopsphere.zip", f, "application/zip")},
            headers=headers,
        )
    assert up_res.status_code == 201
    upload_id = up_res.json()["id"]
    assert up_res.json()["validation_status"] == "valid"

    # Case A: Unreachable local app fails loudly with HTTP 422
    async def unreachable_explore(**kwargs):
        return {
            "reachable": False,
            "resolved_url": "http://localhost:59999",
            "execution_env": "windows",
            "error": "net::ERR_CONNECTION_REFUSED",
            "pages": [],
            "discovered_links": [],
            "observed_api_requests": [],
            "limitations": ["net::ERR_CONNECTION_REFUSED"],
        }

    monkeypatch.setattr("app.services.project_analyzer.explore_live_app", unreachable_explore)
    unreach_res = await phase1_client.post(
        "/api/projects/analyze-and-create",
        json={
            "name": "ShopSphere Local",
            "upload_id": upload_id,
            "target_url": "http://localhost:59999",
        },
        headers=headers,
    )
    assert unreach_res.status_code == 422
    assert "unreachable" in unreach_res.json()["detail"].lower()

    # Case B: Mismatched site is NOT auto-approved (requires_confirmation=True, created=False)
    async def mismatch_explore(**kwargs):
        return {
            "reachable": True,
            "resolved_url": "http://localhost:5175",
            "execution_env": "windows",
            "pages": [{
                "requested_route": "/",
                "final_route": "/",
                "http_status": 200,
                "title": "Completely Unrelated CRM",
                "headings": ["Leads Pipeline"],
                "body_text_length": 400,
                "elements": [{"tag": "button", "accessible_name": "Create Lead", "data_testid": "lead-btn", "selectors": []}],
            }],
            "discovered_links": ["/leads", "/pipeline"],
            "observed_api_requests": [{"method": "GET", "path": "/api/leads", "status": 200}],
            "limitations": [],
        }

    monkeypatch.setattr("app.services.project_analyzer.explore_live_app", mismatch_explore)
    gate_res = await phase1_client.post(
        "/api/projects/analyze-and-create",
        json={
            "name": "Wrong App",
            "upload_id": upload_id,
            "target_url": "http://localhost:5175",
        },
        headers=headers,
    )
    assert gate_res.status_code == 200
    gate_body = gate_res.json()
    assert gate_body["created"] is False
    assert gate_body["requires_confirmation"] is True
    assert gate_body["match_validation"]["approved"] is False

    # Verify mismatch can be saved explicitly only when force_create=True
    override_res = await phase1_client.post(
        "/api/projects/analyze-and-create",
        json={
            "name": "Wrong App Override",
            "upload_id": upload_id,
            "target_url": "http://localhost:5175",
            "force_create": True,
        },
        headers=headers,
    )
    assert override_res.status_code == 200
    assert override_res.json()["created"] is True
    assert override_res.json()["analysis"]["match_status"] in ("mismatch", "weak_match")

    # Case C: Matching live app creates project + analysis + HTML/PDF/JSON artifacts
    async def matching_explore(**kwargs):
        return _mock_live_matching_shopsphere()

    async def fast_report_paths(project_id: str, analysis_id: str, report_data: dict):
        # Exercise real generator (with Chromium mocked out cleanly so fallback PDF validates offline too)
        monkeypatch.setattr(
            "app.services.project_analysis_report._render_pdf_via_playwright_sync",
            lambda html_p, pdf_p: "unit_test_fallback",
        )
        return await generate_and_save_analysis_reports(project_id, analysis_id, report_data)

    monkeypatch.setattr("app.services.project_analyzer.explore_live_app", matching_explore)
    monkeypatch.setattr("app.api.project_analysis.generate_and_save_analysis_reports", fast_report_paths)

    ok_res = await phase1_client.post(
        "/api/projects/analyze-and-create",
        json={
            "name": "ShopSphere QA",
            "description": "Verified E2E storefront",
            "upload_id": upload_id,
            "target_url": "http://localhost:5175",
        },
        headers=headers,
    )
    assert ok_res.status_code == 200
    ok_body = ok_res.json()
    assert ok_body["created"] is True
    project_id = ok_body["project"]["id"]
    assert ok_body["analysis"]["match_status"] == "strong_match"
    assert ok_body["analysis"]["has_html_report"] is True
    assert ok_body["analysis"]["has_pdf_report"] is True
    assert ok_body["analysis"]["has_json_report"] is True

    # GET analysis endpoint
    get_res = await phase1_client.get(f"/api/projects/{project_id}/analysis", headers=headers)
    assert get_res.status_code == 200
    assert get_res.json()["analysis_data"]["metadata"]["ai_calls_used"] == 0

    # Download HTML / JSON / PDF endpoints
    dl_json = await phase1_client.get(f"/api/projects/{project_id}/analysis/download/json", headers=headers)
    assert dl_json.status_code == 200
    assert dl_json.json()["overview"]["project_name"] == "ShopSphere QA"

    dl_html = await phase1_client.get(f"/api/projects/{project_id}/analysis/download/html", headers=headers)
    assert dl_html.status_code == 200
    assert "ShopSphere QA" in dl_html.text

    dl_pdf = await phase1_client.get(f"/api/projects/{project_id}/analysis/download/pdf", headers=headers)
    assert dl_pdf.status_code == 200
    assert dl_pdf.content.startswith(b"%PDF-")

    # Other user cannot access analysis or download
    forbidden_res = await phase1_client.get(f"/api/projects/{project_id}/analysis", headers=other_headers)
    assert forbidden_res.status_code == 404

    # Re-analyze existing project endpoint
    re_res = await phase1_client.post(
        f"/api/projects/{project_id}/analyze",
        json={},
        headers=headers,
    )
    assert re_res.status_code == 200
    assert re_res.json()["match_status"] == "strong_match"

    # Verify DB persistence
    rows = (await phase1_db.execute(select(ProjectAnalysis).where(ProjectAnalysis.project_id == project_id))).scalars().all()
    assert len(rows) == 2
    assert rows[-1].match_confidence >= 70


@pytest.mark.asyncio
async def test_strict_method_path_api_attribution_prevents_false_live_posts(tmp_path, monkeypatch):
    """
    Regression test for Section 4D: passive live GET /api/products or GET /api/categories
    must NEVER mark static POST / PUT / DELETE endpoints on the same path as observed live.
    """
    files = {
        "package.json": json.dumps({"name": "shop-api-check"}),
        "frontend/index.html": "<title>ShopSphere API Check</title>",
        "frontend/src/App.jsx": """
            import { Routes, Route } from 'react-router-dom';
            export default function App() { return <Routes><Route path="/" element={<HomePage />} /></Routes>; }
        """,
        "backend/server.js": """
            const express = require('express');
            const app = express();
            const productRoutes = require('./routes/products');
            const categoryRoutes = require('./routes/categories');
            app.use('/api/products', productRoutes);
            app.use('/api/categories', categoryRoutes);
        """,
        "backend/routes/products.js": """
            const router = require('express').Router();
            router.get('/', (req, res) => res.json([]));
            router.post('/', authenticate, requireAdmin, (req, res) => res.status(201).json({}));
            router.delete('/:id', authenticate, requireAdmin, (req, res) => res.status(204).end());
        """,
        "backend/routes/categories.js": """
            const router = require('express').Router();
            router.get('/', (req, res) => res.json([]));
            router.post('/', authenticate, (req, res) => res.status(201).json({}));
        """,
    }
    zip_path = _make_zip(tmp_path / "api_attr.zip", files)

    async def passive_get_only_explore(**kwargs):
        return {
            "reachable": True,
            "resolved_url": "http://localhost:5175",
            "execution_env": "windows",
            "mutating_requests_sent": 0,
            "pages": [{
                "requested_route": "/",
                "final_route": "/",
                "url": "http://localhost:5175/",
                "http_status": 200,
                "accessibility_status": "explored",
                "title": "ShopSphere API Check",
                "headings": ["Home"],
                "body_text_length": 200,
                "elements": [],
                "page_api_calls": [
                    {"method": "GET", "path": "/api/products", "pathname": "/api/products", "status": 200},
                    {"method": "GET", "path": "/api/categories", "pathname": "/api/categories", "status": 200},
                ],
                "console_errors": [],
            }],
            "discovered_links": [],
            "observed_api_requests": [
                {"method": "GET", "path": "/api/products", "pathname": "/api/products", "status": 200, "triggered_on": "/"},
                {"method": "GET", "path": "/api/categories", "pathname": "/api/categories", "status": 200, "triggered_on": "/"},
            ],
            "limitations": [],
        }

    monkeypatch.setattr("app.services.project_analyzer.explore_live_app", passive_get_only_explore)
    report = await run_local_project_analysis(str(zip_path), "api_attr.zip", "http://localhost:5175")

    endpoints = report["api_inventory"]["endpoints"]
    assert report["api_inventory"]["mutating_requests_sent"] == 0

    get_products = next(e for e in endpoints if e["method"] == "GET" and e["path"] == "/api/products")
    post_products = next(e for e in endpoints if e["method"] == "POST" and e["path"] == "/api/products")
    post_cats = next(e for e in endpoints if e["method"] == "POST" and e["path"] == "/api/categories")
    del_products = next(e for e in endpoints if e["method"] == "DELETE" and e["path"] == "/api/products/:id")

    assert get_products["verification_status"] == "verified_live"
    assert get_products["observed_in_live_run"] is True
    assert get_products["observed_status"] == 200

    for mut_ep in (post_products, post_cats, del_products):
        assert mut_ep["observed_in_live_run"] is False
        assert mut_ep["observed_status"] is None
        assert mut_ep["auth_required"] is True
        assert mut_ep["verification_status"] == "auth_required"


@pytest.mark.asyncio
async def test_component_hierarchy_and_unmatched_selectors_and_confirmed_vs_inferred(tmp_path, monkeypatch):
    files = {
        "package.json": json.dumps({"name": "hierarchy-demo"}),
        "frontend/index.html": "<title>Hierarchy Store</title>",
        "frontend/src/App.jsx": """
            import { Routes, Route } from 'react-router-dom';
            import HomePage from './pages/HomePage';
            import AdminPage from './pages/AdminPage';
            export default function App() {
              return <Routes>
                <Route path="/" element={<HomePage />} />
                <Route path="/admin" element={<AdminPage />} />
              </Routes>;
            }
        """,
        "frontend/src/pages/HomePage.jsx": """
            import ProductGrid from '../components/ProductGrid';
            export default function HomePage() { return <main><ProductGrid /></main>; }
        """,
        "frontend/src/components/ProductGrid.jsx": """
            import ProductCard from './ProductCard';
            export default function ProductGrid() { return <section><ProductCard /></section>; }
        """,
        "frontend/src/components/ProductCard.jsx": """
            export default function ProductCard() {
              return <button data-testid="add-to-cart-btn">Add to Cart</button>;
            }
        """,
        "frontend/src/pages/AdminPage.jsx": """
            export default function AdminPage() {
              return <button data-testid="admin-delete-all">Delete All</button>;
            }
        """,
    }
    zip_path = _make_zip(tmp_path / "hier.zip", files)

    async def hier_explore(**kwargs):
        return {
            "reachable": True,
            "mutating_requests_sent": 0,
            "pages": [
                {
                    "requested_route": "/",
                    "final_route": "/",
                    "http_status": 200,
                    "accessibility_status": "explored",
                    "title": "Hierarchy Store",
                    "headings": ["Storefront"],
                    "body_text_length": 250,
                    "elements": [{
                        "tag": "button",
                        "role": "button",
                        "accessible_name": "Add to Cart",
                        "text": "Add to Cart",
                        "data_testid": "add-to-cart-btn",
                        "visible": True,
                        "enabled": True,
                        "selectors": [{"selector": '[data-testid="add-to-cart-btn"]', "strategy": "data-testid", "match_count": 1, "global_match_count": 1, "is_globally_unique": True}],
                        "primary_selector": '[data-testid="add-to-cart-btn"]',
                        "primary_match_count": 1,
                        "global_match_count": 1,
                    }],
                    "page_api_calls": [],
                    "console_errors": [],
                },
                {
                    "requested_route": "/admin",
                    "final_route": "/login",
                    "http_status": 200,
                    "accessibility_status": "auth_required",
                    "auth_restricted": True,
                    "title": "Login",
                    "headings": ["Sign In"],
                    "body_text_length": 150,
                    "elements": [],
                    "page_api_calls": [],
                    "console_errors": [],
                },
            ],
            "discovered_links": [],
            "observed_api_requests": [],
            "limitations": [],
        }

    monkeypatch.setattr("app.services.project_analyzer.explore_live_app", hier_explore)
    report = await run_local_project_analysis(str(zip_path), "hier.zip", "http://localhost:5175")

    comps = {c["name"]: c for c in report["components"]}
    assert any(c["name"] == "ProductGrid" for c in comps["HomePage"]["child_components"])
    assert any(c["name"] == "ProductCard" for c in comps["ProductGrid"]["child_components"])
    assert "/" in comps["ProductCard"]["routes"]

    unmatched_sels = [u["selector"] for u in report["selector_inventory"]["unmatched"]]
    assert '[data-testid="admin-delete-all"]' in unmatched_sels

    admin_feat = next(f for f in report["features_and_functionality"]["features"] if "Admin" in f["name"])
    assert admin_feat["status"] == "inferred"


@pytest.mark.asyncio
async def test_selective_project_intelligence_and_single_ai_call_test_plan_generation(
    phase1_client, phase1_db, owner_user, tmp_path, monkeypatch
):
    from types import SimpleNamespace
    from app.services import ai_service
    from app.services.project_intelligence_context import select_relevant_project_intelligence

    _, owner_token = owner_user
    headers = {"Authorization": f"Bearer {owner_token}"}

    # 1. Build ShopSphere-like zip, upload, and persist analyzed project
    zip_path = _make_zip(tmp_path / "intel.zip", _sample_fullstack_files("ShopSphere/"))
    with open(zip_path, "rb") as f:
        up_res = await phase1_client.post("/api/uploads", files={"file": ("intel.zip", f, "application/zip")}, headers=headers)
    assert up_res.status_code == 201
    upload_id = up_res.json()["id"]

    async def match_explore(**kwargs):
        return _mock_live_matching_shopsphere()

    async def fast_reports(project_id: str, analysis_id: str, report_data: dict):
        monkeypatch.setattr(
            "app.services.project_analysis_report._render_pdf_via_playwright_sync",
            lambda html_p, pdf_p: "unit_test_fallback",
        )
        return await generate_and_save_analysis_reports(project_id, analysis_id, report_data)

    monkeypatch.setattr("app.services.project_analyzer.explore_live_app", match_explore)
    monkeypatch.setattr("app.api.project_analysis.generate_and_save_analysis_reports", fast_reports)

    create_res = await phase1_client.post(
        "/api/projects/analyze-and-create",
        json={"name": "ShopSphere Intel", "upload_id": upload_id, "target_url": "http://localhost:5175"},
        headers=headers,
    )
    assert create_res.status_code == 200
    body = create_res.json()
    assert body["created"] is True
    project_id = body["project"]["id"]
    report_data = body["analysis"]["analysis_data"]

    # Check deterministic context selection excludes unrelated clutter cleanly
    sel_out = select_relevant_project_intelligence(report_data, "Test product search and sorting")
    assert sel_out["selection_summary"]["ai_calls_used"] == 0
    assert "/products" in sel_out["context_text"]
    assert "price_asc" in sel_out["context_text"]
    assert "search-input" in sel_out["context_text"]

    # 2. Trigger POST /api/test-plans/generate with mocked single AI call (Groq/Gemini)
    monkeypatch.setattr(settings, "AI_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "test-key")
    monkeypatch.setattr(settings, "AI_DOM_GROUNDING_ENABLED", False)

    captured_prompts = []

    class FakeModel:
        def __init__(self, *args, **kwargs):
            pass

        async def generate_content_async(self, prompt, request_options=None):
            captured_prompts.append(prompt)
            payload = {
                "name": "Product Search & Sorting Plan",
                "total_test_cases": 1,
                "test_cases": [{
                    "id": "TC-001",
                    "name": "Sort products by price",
                    "description": "Search and sort catalog",
                    "category": "Catalog",
                    "priority": "high",
                    "test_type": "UI",
                    "preconditions": ["Store running"],
                    "steps": ["1. Navigate to /products", "2. Select price_asc"],
                    "expected_result": "Sorted ascending",
                    "selectors": ['[data-testid="sort-dropdown"]'],
                }],
                "steps": [
                    {"order": 1, "test_case_id": "TC-001", "title": "Open products page", "action_type": "navigate", "value": "http://localhost:5175/products"},
                    {"order": 2, "test_case_id": "TC-001", "title": "Select low to high sort", "action_type": "select", "selector": '[data-testid="sort-dropdown"]', "value": "price_asc"},
                ],
                "assumptions": [],
                "warnings": [],
                "execution_metadata": {},
            }
            return SimpleNamespace(
                text=json.dumps(payload),
                candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))],
            )

    monkeypatch.setattr(ai_service.genai, "configure", lambda **kw: None)
    monkeypatch.setattr(ai_service.genai, "GenerativeModel", FakeModel)

    with ai_service.track_ai_requests() as tracker:
        plan_res = await phase1_client.post(
            "/api/test-plans/generate",
            json={"project_id": project_id, "requirements": "Test product search and sorting on /products"},
            headers=headers,
        )

    assert plan_res.status_code == 201, plan_res.text
    assert tracker.outbound_requests == 1
    assert len(captured_prompts) == 1
    assert "RELEVANT PROJECT INTELLIGENCE" in captured_prompts[0]
    assert '[data-testid="sort-dropdown"]' in captured_prompts[0]
    assert "price_asc" in captured_prompts[0]
    plan_json = plan_res.json()
    assert plan_json["execution_metadata"]["project_intelligence_used"] is True
    assert plan_json["execution_metadata"]["api_calls_made"] == 1


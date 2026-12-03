"""
Local Project Intelligence Engine orchestrator (Phase 1 & Safe Upgrade v2.0).

Coordinates with 0 external AI API calls:
1. Safe isolated ZIP extraction
2. Static source-code analysis (routes, component hierarchy, APIs, DB models)
3. Read-only live Playwright route-by-route exploration (GET only; mutating_requests_sent=0)
4. Evidence-backed Source-Code <-> Live DOM & Selector Intelligence mapping
5. Strict Method+Path API classification & Database-to-Feature linking
6. Multi-signal ZIP-vs-URL match validation
7. Reusable structured Project Intelligence JSON assembly (schema_version=2.0.0)
"""
import fnmatch
import re
import shutil
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from app.services.project_live_explorer import explore_live_app
from app.services.project_matcher import validate_zip_url_match
from app.services.project_static_analyzer import analyze_source_directory
from app.services.upload_service import safe_extract_archive


def _norm_route(r: str) -> str:
    p = (r or "").strip().split("?", 1)[0]
    if not p.startswith("/"):
        p = "/" + p
    if len(p) > 1 and p.endswith("/"):
        p = p[:-1]
    return p


def _norm_api_path(r: str) -> str:
    p = _norm_route(r).lower()
    p = re.sub(r":[^/]+|\{[^}]+\}", ":param", p)
    p = re.sub(r"/\d+(?=/|$)", "/:param", p)
    p = re.sub(r"/[0-9a-f]{8}-[0-9a-f-]{27,}(?=/|$)", "/:param", p)
    return p


def _route_matches_pattern(pattern: str, concrete: str) -> bool:
    sp = _norm_route(pattern).lower().strip("/").split("/")
    cp = _norm_route(concrete).lower().strip("/").split("/")
    if len(sp) != len(cp):
        return False
    for s_seg, c_seg in zip(sp, cp):
        if s_seg.startswith(":") or (s_seg.startswith("{") and s_seg.endswith("}")):
            continue
        if s_seg != c_seg:
            return False
    return True


def _build_source_dom_mapping(
    static_data: Dict[str, Any],
    live_data: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Correlate static components / UI elements to verified live DOM selectors,
    evaluating global uniqueness, scoped container uniqueness, confidence, and evidence.
    """
    components = static_data.get("ui_components") or []
    pages = live_data.get("pages") or []

    testid_to_comp: Dict[str, Dict[str, Any]] = {}
    dyn_patterns_to_comp: List[Tuple[str, Dict[str, Any]]] = []
    comp_by_name_route: Dict[Tuple[str, str], Dict[str, Any]] = {}

    for comp in components:
        src_info = {
            "component_id": comp.get("component_id") or f"comp:{comp.get('source_file', '')}",
            "component": comp.get("name") or "",
            "source_file": comp.get("source_file") or "",
            "routes": comp.get("routes") or [],
            "parent_components": [p.get("name") for p in (comp.get("parent_components") or []) if p.get("name")],
            "child_components": [c.get("name") for c in (comp.get("child_components") or []) if c.get("name")],
        }
        for tid in comp.get("testids") or []:
            testid_to_comp.setdefault(tid, src_info)
        for pat in comp.get("dynamic_testid_patterns") or []:
            dyn_patterns_to_comp.append((pat, src_info))
        for rt in src_info["routes"]:
            comp_by_name_route[(src_info["component"].lower(), _norm_route(rt).lower())] = src_info

    selector_inventory: List[Dict[str, Any]] = []
    seen_sel_keys: Set[Tuple[str, str]] = set()
    mappings: List[Dict[str, Any]] = []
    observed_testids: Set[str] = set()
    comp_live_routes: Dict[str, Set[str]] = defaultdict(set)
    comp_live_elements_count: Dict[str, int] = defaultdict(int)

    for page in pages:
        page_route = _norm_route(page.get("final_route") or page.get("requested_route") or "/")
        for el in page.get("elements") or []:
            tid = el.get("data_testid") or ""
            if tid:
                observed_testids.add(tid)

            src_match: Optional[Dict[str, Any]] = None
            match_reason: Optional[str] = None
            confidence = 0.0

            # 1. Exact data-testid match in source component
            if tid and tid in testid_to_comp:
                src_match = testid_to_comp[tid]
                route_confirmed = any(_route_matches_pattern(sr, page_route) or _norm_route(sr).lower() == page_route.lower() for sr in src_match["routes"])
                confidence = 0.96 if route_confirmed else 0.88
                match_reason = f"Exact data-testid '{tid}' defined in {src_match['source_file']}"
            # 2. Dynamic template data-testid match (e.g. `product-card-*`)
            elif tid:
                for pat, sinfo in dyn_patterns_to_comp:
                    if fnmatch.fnmatch(tid, pat):
                        src_match = sinfo
                        confidence = 0.86
                        match_reason = f"Dynamic data-testid pattern '{pat}' matched runtime '{tid}' in {sinfo['source_file']}"
                        break

            # 3. Verified accessible label/placeholder match scoped carefully to route components
            if not src_match:
                el_label = (el.get("accessible_name") or el.get("text") or el.get("placeholder") or "").strip().lower()
                if el_label and len(el_label) >= 2:
                    for sel_static in static_data.get("ui_elements") or []:
                        s_lbl = (sel_static.get("label") or sel_static.get("placeholder") or "").strip().lower()
                        if s_lbl and s_lbl == el_label:
                            s_file = sel_static.get("source_file") or ""
                            c_obj = next((c for c in components if c.get("source_file") == s_file), None)
                            c_routes = (c_obj or {}).get("routes") or []
                            route_ok = not c_routes or any(
                                _norm_route(cr).lower() == page_route.lower() or _route_matches_pattern(cr, page_route)
                                for cr in c_routes
                            )
                            if route_ok:
                                src_match = {
                                    "component_id": f"comp:{s_file}",
                                    "component": sel_static.get("component") or "",
                                    "source_file": s_file,
                                    "routes": c_routes,
                                    "parent_components": [p.get("name") for p in ((c_obj or {}).get("parent_components") or []) if p.get("name")],
                                    "child_components": [c.get("name") for c in ((c_obj or {}).get("child_components") or []) if c.get("name")],
                                }
                                confidence = 0.78 if c_routes else 0.68
                                match_reason = f"UI control label '{el_label}' matched {sel_static.get('kind')} in {s_file}"
                                break

            if src_match:
                comp_live_routes[src_match["component_id"]].add(page_route)
                comp_live_elements_count[src_match["component_id"]] += 1

            parent_ctx = el.get("parent_context")
            for cand in el.get("selectors") or []:
                sel_str = cand.get("selector")
                if not sel_str:
                    continue
                k = (page_route, sel_str)
                if k in seen_sel_keys:
                    continue
                seen_sel_keys.add(k)

                strategy = cand.get("strategy") or "css"
                mc = cand.get("match_count", 0)
                global_mc = cand.get("global_match_count", mc)
                is_globally_unique = bool(cand.get("is_globally_unique", global_mc == 1 and strategy != "scoped-container"))
                is_scoped_unique = bool(cand.get("is_scoped_unique", strategy == "scoped-container" and mc == 1))
                is_unique = is_globally_unique or is_scoped_unique

                if is_globally_unique:
                    tier = "unique_global"
                    sel_conf = 0.96 if strategy in ("data-testid", "id") else (0.86 if strategy in ("aria-label", "name") else 0.76)
                elif is_scoped_unique:
                    tier = "scoped_unique"
                    sel_conf = 0.90
                elif mc > 1:
                    tier = "ambiguous"
                    sel_conf = 0.42
                else:
                    tier = "weak"
                    sel_conf = 0.35

                selector_inventory.append({
                    "selector": sel_str,
                    "strategy": strategy,
                    "tier": tier,
                    "page_route": page_route,
                    "route_id": f"route:{page_route}",
                    "match_count": mc,
                    "global_match_count": global_mc,
                    "is_unique": is_unique,
                    "is_globally_unique": is_globally_unique,
                    "is_scoped_unique": is_scoped_unique,
                    "confidence": round(sel_conf, 2),
                    "element_tag": el.get("tag"),
                    "element_role": el.get("role"),
                    "element_label": el.get("accessible_name") or el.get("text") or el.get("placeholder"),
                    "parent_selector": parent_ctx.get("parent_selector") if parent_ctx else None,
                    "parent_heading": parent_ctx.get("parent_heading") if parent_ctx else None,
                    "item_href": parent_ctx.get("item_href") if parent_ctx else None,
                    "source_component": src_match["component"] if src_match else None,
                    "source_component_id": src_match["component_id"] if src_match else None,
                    "source_file": src_match["source_file"] if src_match else None,
                    "verified_in_live_dom": True,
                })

            if src_match and el.get("primary_selector"):
                mappings.append({
                    "id": f"map:{page_route}:{len(mappings) + 1}",
                    "component_name": src_match["component"],
                    "component_id": src_match["component_id"],
                    "source_file": src_match["source_file"],
                    "parent_component": src_match["parent_components"][0] if src_match["parent_components"] else None,
                    "child_components": src_match["child_components"],
                    "route": page_route,
                    "element_type": el.get("role") or el.get("tag"),
                    "accessible_name": el.get("accessible_name") or el.get("text") or el.get("placeholder"),
                    "testid": tid or None,
                    "selector": el.get("primary_selector"),
                    "match_count": el.get("primary_match_count", 0),
                    "global_match_count": el.get("global_match_count", 0),
                    "is_unique": el.get("primary_match_count", 0) == 1,
                    "is_scoped_unique": bool(el.get("is_scoped_unique")),
                    "parent_dom_context": parent_ctx,
                    "evidence": match_reason or "Matched live runtime DOM element",
                    "confidence": round(confidence, 2),
                })

    # Track static testids that were NEVER seen on any visited live page (unmatched selectors)
    dyn_pats = set(static_data.get("dynamic_testid_patterns") or [])
    unmatched_selectors: List[Dict[str, Any]] = []
    for stid in static_data.get("static_testids") or []:
        if stid not in observed_testids:
            sinfo = testid_to_comp.get(stid)
            unmatched_selectors.append({
                "selector": f'[data-testid="{stid}"]',
                "strategy": "data-testid",
                "tier": "unmatched",
                "page_route": (sinfo["routes"][0] if sinfo and sinfo["routes"] else None),
                "match_count": 0,
                "global_match_count": 0,
                "is_unique": False,
                "is_globally_unique": False,
                "is_scoped_unique": False,
                "confidence": 0.0,
                "source_component": sinfo["component"] if sinfo else None,
                "source_file": sinfo["source_file"] if sinfo else None,
                "verified_in_live_dom": False,
                "reason": "Found in source code, not observed in inspected public runtime routes (may be auth-gated, conditional, or unvisited).",
            })
    for pat in dyn_pats:
        if not any(fnmatch.fnmatch(obs, pat) for obs in observed_testids):
            sinfo = next((s for p, s in dyn_patterns_to_comp if p == pat), None)
            unmatched_selectors.append({
                "selector": f'[data-testid="{pat}"]',
                "strategy": "dynamic-testid-pattern",
                "tier": "unmatched",
                "page_route": (sinfo["routes"][0] if sinfo and sinfo["routes"] else None),
                "match_count": 0,
                "global_match_count": 0,
                "is_unique": False,
                "is_globally_unique": False,
                "is_scoped_unique": False,
                "confidence": 0.0,
                "source_component": sinfo["component"] if sinfo else None,
                "source_file": sinfo["source_file"] if sinfo else None,
                "verified_in_live_dom": False,
                "reason": "Dynamic template pattern not observed in visited runtime pages.",
            })

    selectors_out = selector_inventory[:600]
    unique_global_list = [s for s in selectors_out if s["tier"] == "unique_global"]
    scoped_unique_list = [s for s in selectors_out if s["tier"] == "scoped_unique"]
    ambiguous_list = [s for s in selectors_out if s["tier"] == "ambiguous"]
    weak_list = [s for s in selectors_out if s["tier"] == "weak"]

    return {
        "selectors": selectors_out,
        "unique_global_count": len(unique_global_list),
        "scoped_unique_count": len(scoped_unique_list),
        "unique_count": len(unique_global_list) + len(scoped_unique_list),
        "ambiguous_count": len(ambiguous_list),
        "weak_count": len(weak_list),
        "unmatched_count": len(unmatched_selectors),
        "unmatched": unmatched_selectors[:200],
        "source_to_dom_links": mappings[:300],
        "comp_live_routes": {k: sorted(v) for k, v in comp_live_routes.items()},
        "comp_live_elements_count": dict(comp_live_elements_count),
    }


def _merge_routes_section(
    static_data: Dict[str, Any],
    live_data: Dict[str, Any],
    selectors_by_route: Dict[str, List[Dict[str, Any]]],
    components: List[Dict[str, Any]],
) -> Dict[str, Any]:
    static_routes = static_data.get("routes") or []
    live_pages = live_data.get("pages") or []

    comp_by_route: Dict[str, List[str]] = defaultdict(list)
    for comp in components:
        cname = comp.get("name")
        for rt in comp.get("routes") or []:
            nr = _norm_route(rt).lower()
            if cname and cname not in comp_by_route[nr]:
                comp_by_route[nr].append(cname)

    combined: List[Dict[str, Any]] = []
    seen_live_req: Set[str] = set()

    for p in live_pages:
        req_r = _norm_route(p.get("requested_route") or "/")
        seen_live_req.add(req_r.lower())
        matched_static = next(
            (sr for sr in static_routes if _norm_route(sr.get("path", "")).lower() == req_r.lower()),
            None,
        )
        if not matched_static:
            matched_static = next(
                (sr for sr in static_routes if _route_matches_pattern(sr.get("path", ""), req_r)),
                None,
            )

        route_sels = selectors_by_route.get(req_r, [])
        static_pattern_key = _norm_route(matched_static.get("path", "")).lower() if matched_static else req_r.lower()
        connected_comps = list(dict.fromkeys([
            *(comp_by_route.get(req_r.lower(), [])),
            *(comp_by_route.get(static_pattern_key, [])),
        ]))
        if matched_static and matched_static.get("component") and matched_static["component"] not in connected_comps:
            connected_comps.insert(0, matched_static["component"])

        acc_status = p.get("accessibility_status") or ("auth_required" if p.get("auth_restricted") else "explored")
        combined.append({
            "route_id": f"route:{req_r}",
            "route": req_r,
            "final_route": p.get("final_route"),
            "http_status": p.get("http_status"),
            "accessibility_status": acc_status,
            "title": p.get("title"),
            "meta_description": p.get("meta_description"),
            "load_time_ms": p.get("load_time_ms"),
            "headings": p.get("headings") or [],
            "sections": p.get("sections") or [],
            "forms": p.get("forms") or [],
            "landmarks": p.get("landmarks") or {},
            "static_source": matched_static.get("source_file") if matched_static else None,
            "static_pattern": matched_static.get("path") if matched_static else None,
            "component": matched_static.get("component") if matched_static else None,
            "connected_components": connected_comps,
            "live_explored": acc_status in ("explored", "partial", "auth_required"),
            "auth_restricted": acc_status == "auth_required",
            "element_count": len(p.get("elements") or []),
            "unique_selector_count": sum(1 for s in route_sels if s["is_unique"]),
            "ambiguous_selector_count": sum(1 for s in route_sels if not s["is_unique"]),
            "api_calls": p.get("page_api_calls") or [],
            "console_errors": p.get("console_errors") or [],
        })

    # Include unvisited static routes clearly marked `static_only_unvisited` (never pretend explored!)
    for sr in static_routes:
        r = _norm_route(sr.get("path", ""))
        if r in ("/*", "*") or r.lower() in seen_live_req:
            continue
        matched_sample = next(
            (p for p in live_pages if _route_matches_pattern(r, p.get("requested_route") or "")),
            None,
        )
        connected_comps = comp_by_route.get(r.lower(), [])
        if sr.get("component") and sr["component"] not in connected_comps:
            connected_comps = [sr["component"], *connected_comps]

        combined.append({
            "route_id": f"route:{r}",
            "route": r,
            "final_route": matched_sample.get("final_route") if matched_sample else None,
            "http_status": matched_sample.get("http_status") if matched_sample else None,
            "accessibility_status": (
                f"explored_via_sample ({matched_sample.get('requested_route')})"
                if matched_sample else "static_only_unvisited"
            ),
            "title": matched_sample.get("title") if matched_sample else None,
            "load_time_ms": matched_sample.get("load_time_ms") if matched_sample else None,
            "headings": matched_sample.get("headings") if matched_sample else [],
            "sections": [],
            "forms": [],
            "landmarks": {},
            "static_source": sr.get("source_file"),
            "static_pattern": r,
            "component": sr.get("component"),
            "connected_components": connected_comps,
            "live_explored": bool(matched_sample),
            "auth_restricted": bool(matched_sample and matched_sample.get("auth_restricted")),
            "element_count": len(matched_sample.get("elements") or []) if matched_sample else 0,
            "unique_selector_count": 0,
            "ambiguous_selector_count": 0,
            "api_calls": [],
            "console_errors": [],
            "dynamic_route": bool(sr.get("dynamic")),
            "sample_url_explored": matched_sample.get("requested_route") if matched_sample else None,
        })

    status_counts: Dict[str, int] = defaultdict(int)
    for row in combined:
        st = row["accessibility_status"]
        bucket = "explored" if st.startswith("explored") else st
        status_counts[bucket] += 1

    # Trim heavy inline DOM element arrays from pages_and_routes.live_pages summaries so storage isn't duplicated unnecessarily
    compact_live_pages = [
        {k: v for k, v in p.items() if k != "elements"}
        for p in live_pages
    ]

    return {
        "static_routes": static_routes,
        "live_pages": compact_live_pages,
        "discovered_links": live_data.get("discovered_links") or [],
        "combined": combined,
        "status_breakdown": dict(status_counts),
    }


def _merge_api_inventory(
    static_data: Dict[str, Any],
    live_data: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Correlate static API endpoints with live observed XHR/fetch requests using BOTH
    HTTP method AND normalized path. Prevents false attribution of read-only GETs
    onto uncalled POST/PUT/DELETE endpoints.
    """
    static_eps = static_data.get("api_endpoints") or []
    observed = live_data.get("observed_api_requests") or []

    observed_by_method_path: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for req in observed:
        meth = (req.get("method") or "GET").upper()
        norm_p = _norm_api_path(req.get("pathname") or req.get("path") or "")
        observed_by_method_path[(meth, norm_p)].append(req)

    merged: List[Dict[str, Any]] = []
    matched_live_keys: Set[Tuple[str, str]] = set()

    for ep in static_eps:
        meth = (ep.get("method") or "GET").upper()
        raw_path = ep.get("path") or "/"
        norm_p = _norm_api_path(raw_path)
        obs_matches = list(observed_by_method_path.get((meth, norm_p), []))
        # Also match parameterized static route against concrete live request (same method ONLY!)
        if not obs_matches and ":param" in norm_p:
            for (om, op), orecs in observed_by_method_path.items():
                if om == meth and _route_matches_pattern(norm_p, op):
                    obs_matches.extend(orecs)
                    matched_live_keys.add((om, op))

        if obs_matches:
            matched_live_keys.add((meth, norm_p))
            for om_req in obs_matches:
                matched_live_keys.add((meth, _norm_api_path(om_req.get("pathname") or om_req.get("path") or "")))

        obs_status = obs_matches[0].get("status") if obs_matches else None
        is_auth_required = bool(ep.get("auth_required")) or (obs_status in (401, 403))

        if obs_matches:
            if obs_status in (401, 403):
                ver_status = "auth_required"
                ev = f"Observed {meth} {raw_path} returning HTTP {obs_status} during live crawl."
            elif obs_status is not None and obs_status >= 400:
                ver_status = "failed_live"
                ev = f"Observed {meth} {raw_path} returning HTTP {obs_status} during live crawl."
            else:
                ver_status = "verified_live"
                triggered = sorted({r.get("triggered_on", "/") for r in obs_matches if r.get("triggered_on")})
                ev = f"Verified live {meth} {obs_status} triggered by app on {', '.join(triggered[:3]) or '/'}."
        else:
            ver_status = "auth_required" if is_auth_required else "source_only_not_tested"
            ev = (
                f"Static {meth} route with auth middleware ({', '.join(ep.get('auth_middlewares') or [])}); not executed during read-only crawl."
                if is_auth_required
                else f"Found statically in {ep.get('source_file')}; not executed during read-only discovery."
            )

        merged.append({
            "api_id": f"api:{meth}:{raw_path}",
            "method": meth,
            "path": raw_path,
            "source_file": ep.get("source_file"),
            "framework": ep.get("framework"),
            "source": ep.get("source"),
            "auth_required": is_auth_required,
            "auth_middlewares": ep.get("auth_middlewares") or [],
            "frontend_callers": ep.get("frontend_callers") or [],
            "related_db_models": ep.get("related_db_models") or [],
            "related_features": [],
            "observed_in_live_run": len(obs_matches) > 0,
            "observed_status": obs_status,
            "verification_status": ver_status,
            "evidence": ev,
        })

    # Add runtime requests that were NOT matched to any static endpoint (matching exact method+path)
    seen_unmapped: Set[Tuple[str, str]] = set()
    for req in observed:
        meth = (req.get("method") or "GET").upper()
        norm_p = _norm_api_path(req.get("pathname") or req.get("path") or "")
        if (meth, norm_p) in matched_live_keys or (meth, norm_p) in seen_unmapped:
            continue
        seen_unmapped.add((meth, norm_p))
        status_code = req.get("status")
        merged.append({
            "api_id": f"api:{meth}:{req.get('path')}",
            "method": meth,
            "path": req.get("path"),
            "source_file": None,
            "framework": "Runtime Network",
            "source": "live_xhr",
            "auth_required": status_code in (401, 403),
            "auth_middlewares": [],
            "frontend_callers": [],
            "related_db_models": [],
            "related_features": [],
            "observed_in_live_run": True,
            "observed_status": status_code,
            "verification_status": (
                "auth_required" if status_code in (401, 403)
                else ("failed_live" if status_code is not None and status_code >= 400 else "observed_live_unmapped")
            ),
            "evidence": f"Observed runtime {meth} ({status_code}) on {req.get('triggered_on', '/')}; no matching static route string.",
        })

    by_status: Dict[str, int] = defaultdict(int)
    by_method: Dict[str, int] = defaultdict(int)
    for ep in merged:
        by_status[ep["verification_status"]] += 1
        by_method[ep["method"]] += 1

    return {
        "endpoints": merged[:250],
        "static_count": len(static_eps),
        "live_observed_count": len(observed),
        "mutating_requests_sent": int(live_data.get("mutating_requests_sent", 0)),
        "by_status": dict(by_status),
        "by_method": dict(by_method),
        "observed_requests": observed,
    }


def _build_feature_inventory(
    routes_combined: List[Dict[str, Any]],
    components: List[Dict[str, Any]],
    live_elements: List[Dict[str, Any]],
    select_controls: List[Dict[str, Any]],
    api_endpoints: List[Dict[str, Any]],
    db_models: List[Dict[str, Any]],
    auth_signals: List[str],
) -> List[Dict[str, Any]]:
    """
    Build confirmed vs inferred features from multi-layer evidence (routes + components +
    live controls + APIs + DB models). Never confirms a feature from keywords alone.
    """
    feature_specs = [
        ("auth", "Authentication & User Accounts", ["login", "register", "auth", "forgot-password", "password", "session", "token"]),
        ("catalog", "Product Catalog & Category Browsing", ["product", "catalog", "category", "categories", "bestseller", "featured"]),
        ("search_sort", "Search, Filtering & Sorting", ["search", "filter", "sort", "query", "category-filter", "sort-dropdown"]),
        ("product_detail", "Product Detail & Reviews", ["productdetail", "review", "rating", "/products/:id", "add to cart", "stock"]),
        ("cart", "Shopping Cart Management", ["cart", "basket", "quantity", "subtotal", "remove from cart"]),
        ("checkout", "Checkout & Payments", ["checkout", "shipping", "payment", "place order"]),
        ("orders", "Order History & Tracking", ["order", "orders", "orderitem", "tracking", "status"]),
        ("wishlist", "Wishlist & Saved Items", ["wishlist", "favorite", "saved"]),
        ("account", "User Account & Addresses", ["account", "profile", "address", "addresses"]),
        ("admin", "Admin Dashboard & Management", ["admin", "manage", "dashboard", "inventory", "create product"]),
        ("info", "Support, Contact & Informational Pages", ["contact", "about", "faq", "help"]),
    ]

    features: List[Dict[str, Any]] = []
    for fid, fname, keywords in feature_specs:
        rel_routes = [
            r for r in routes_combined
            if any(kw in (r.get("route") or "").lower() or kw in (r.get("static_source") or "").lower() for kw in keywords)
        ]
        rel_comps = [
            c for c in components
            if any(
                kw in (c.get("name") or "").lower() or kw in (c.get("source_file") or "").lower()
                or any(kw in r.lower() for r in (c.get("routes") or []))
                for kw in keywords
            )
        ]
        rel_apis = [
            ep for ep in api_endpoints
            if any(kw in (ep.get("path") or "").lower() or kw in (ep.get("source_file") or "").lower() for kw in keywords)
        ]
        rel_models = [
            m for m in db_models
            if any(kw in (m.get("name") or "").lower() or any(kw in f.lower() for f in (m.get("fields") or [])) for kw in keywords)
        ]
        rel_live_elems = [
            el for el in live_elements
            if any(
                kw in (el.get("page_route") or "").lower()
                or kw in (el.get("accessible_name") or "").lower()
                or kw in (el.get("data_testid") or "").lower()
                for kw in keywords
            )
        ]

        if not rel_routes and not rel_apis and not rel_models and not rel_comps:
            continue

        evidence: List[str] = []
        gaps: List[str] = []

        if rel_routes:
            explored_rt = [r["route"] for r in rel_routes if r.get("accessibility_status") in ("explored", "partial") or str(r.get("accessibility_status", "")).startswith("explored")]
            auth_rt = [r["route"] for r in rel_routes if r.get("auth_restricted")]
            unvisited_rt = [r["route"] for r in rel_routes if r.get("accessibility_status") == "static_only_unvisited"]
            if explored_rt:
                evidence.append(f"Explored accessible route(s): {', '.join(explored_rt[:4])}")
            if auth_rt:
                gaps.append(f"Route(s) require authentication during anonymous crawl: {', '.join(auth_rt[:4])}")
            if unvisited_rt:
                gaps.append(f"Static route(s) not directly explored: {', '.join(unvisited_rt[:4])}")
        if rel_comps:
            evidence.append(f"Source component(s): {', '.join(c['name'] for c in rel_comps[:4])}")
        if rel_live_elems:
            evidence.append(f"Observed {len(rel_live_elems)} live interactive UI control(s) on rendered routes.")
        if fid == "search_sort" and select_controls:
            evidence.append(f"Inspected {len(select_controls)} live <select> sort/filter control(s).")
        live_apis = [a for a in rel_apis if a.get("verification_status") == "verified_live"]
        if live_apis:
            evidence.append(f"Live verified API(s): {', '.join(a['method'] + ' ' + a['path'] for a in live_apis[:3])}")
        elif rel_apis:
            evidence.append(f"Static API definition(s): {', '.join(a['method'] + ' ' + a['path'] for a in rel_apis[:3])}")
            gaps.append("Endpoints were identified in source code but not exercised in read-only discovery.")
        if rel_models:
            evidence.append(f"Database model(s): {', '.join(m['name'] for m in rel_models[:4])}")
        if fid == "auth" and auth_signals:
            evidence.append(auth_signals[0])

        # Determine confirmed vs inferred strictly from multi-layer proof (never keyword-only)
        has_live_dom_or_api = bool(rel_live_elems or live_apis or any(r.get("accessibility_status") == "explored" and r.get("element_count", 0) > 0 for r in rel_routes))
        has_static_structure = bool(rel_routes or rel_apis or rel_comps or rel_models)

        if has_live_dom_or_api and has_static_structure and not (all(r.get("auth_restricted") for r in rel_routes) and rel_routes):
            status = "confirmed"
            conf = min(0.98, 0.72 + (0.08 if live_apis else 0.0) + (0.08 if rel_live_elems else 0.0) + (0.05 if rel_models else 0.0) + (0.05 if rel_comps else 0.0))
        else:
            status = "inferred"
            conf = min(0.68, 0.35 + (0.12 if rel_routes else 0.0) + (0.10 if rel_apis else 0.0) + (0.08 if rel_models else 0.0))

        # Tag related APIs with feature back-reference cleanly
        for api_ep in rel_apis:
            if fname not in api_ep["related_features"]:
                api_ep["related_features"].append(fname)

        features.append({
            "feature_id": f"feat:{fid}",
            "name": fname,
            "status": status,
            "confidence": round(conf, 2),
            "confidence_tier": "high" if conf >= 0.8 else ("medium" if conf >= 0.5 else "low"),
            "related_routes": [r["route"] for r in rel_routes[:10]],
            "related_components": [c["name"] for c in rel_comps[:10]],
            "related_apis": [f"{a['method']} {a['path']}" for a in rel_apis[:12]],
            "related_db_models": [m["name"] for m in rel_models[:6]],
            "evidence": evidence,
            "gaps": gaps,
        })

    return features


async def run_local_project_analysis(
    zip_path: str,
    zip_filename: str,
    target_url: str,
    project_name_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Execute complete local static + read-only live Playwright project analysis
    using 0 AI API calls.
    """
    extract_root = Path(tempfile.mkdtemp(prefix="ts_analyze_"))
    try:
        extraction = safe_extract_archive(zip_path, extract_root)
        if not extraction["valid"]:
            raise ValueError("; ".join(extraction["errors"]) or "Uploaded ZIP archive is invalid.")
        static_data = analyze_source_directory(extract_root, extraction_meta=extraction)
    finally:
        shutil.rmtree(extract_root, ignore_errors=True)

    # Prioritize core non-dynamic routes across catalog, auth, cart, checkout, account, orders, admin
    priority_order = ("/", "/products", "/search", "/cart", "/wishlist", "/login", "/register", "/checkout", "/orders", "/account", "/profile", "/addresses", "/admin", "/contact", "/about")
    all_non_dyn = [r["path"] for r in (static_data.get("routes") or []) if r.get("path") and not r.get("dynamic")]
    prioritized_candidates: List[str] = [p for p in priority_order if p in all_non_dyn or p == "/"]
    for rp in all_non_dyn:
        if rp not in prioritized_candidates:
            prioritized_candidates.append(rp)

    live_data = await explore_live_app(target_url=target_url, candidate_routes=prioritized_candidates, max_pages=20)
    match_validation = validate_zip_url_match(static_data, live_data)
    dom_mapping = _build_source_dom_mapping(static_data, live_data)

    # Build enriched Component Explorer objects (hierarchy + live routes + elements + API callers)
    enriched_components: List[Dict[str, Any]] = []
    comp_live_routes = dom_mapping["comp_live_routes"]
    comp_live_el_counts = dom_mapping["comp_live_elements_count"]
    for comp in static_data.get("ui_components") or []:
        cid = comp.get("component_id") or f"comp:{comp.get('source_file', '')}"
        enriched_components.append({
            "component_id": cid,
            "name": comp.get("name"),
            "role": comp.get("role"),
            "source_file": comp.get("source_file"),
            "parent_components": comp.get("parent_components") or [],
            "child_components": comp.get("child_components") or [],
            "routes": sorted(dict.fromkeys([*(comp.get("routes") or []), *(comp_live_routes.get(cid, []))])),
            "api_callers": comp.get("api_callers") or [],
            "testids": comp.get("testids") or [],
            "dynamic_testid_patterns": comp.get("dynamic_testid_patterns") or [],
            "has_form": bool(comp.get("has_form")),
            "static_element_count": comp.get("interactive_count", 0),
            "live_element_count": comp_live_el_counts.get(cid, 0),
        })

    selectors_by_route: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for sel in dom_mapping["selectors"]:
        selectors_by_route[sel["page_route"]].append(sel)

    pages_and_routes = _merge_routes_section(static_data, live_data, selectors_by_route, enriched_components)
    api_inventory = _merge_api_inventory(static_data, live_data)

    # Deduplicated UI element inventory referencing route_id & component_id cleanly
    source_comp_by_selector: Dict[Tuple[str, str], Dict[str, Any]] = {
        (lnk["route"], lnk["selector"]): lnk
        for lnk in dom_mapping["source_to_dom_links"]
    }
    live_elements_flat: List[Dict[str, Any]] = []
    select_controls: List[Dict[str, Any]] = []
    for p in live_data.get("pages") or []:
        route = _norm_route(p.get("final_route") or p.get("requested_route") or "/")
        for idx, el in enumerate(p.get("elements") or [], start=1):
            prim_sel = el.get("primary_selector")
            comp_link = source_comp_by_selector.get((route, prim_sel or "")) if prim_sel else None
            global_mc = el.get("global_match_count", el.get("primary_match_count", 0))
            prim_mc = el.get("primary_match_count", 0)
            is_scoped = bool(el.get("is_scoped_unique"))
            el_conf = (
                0.95 if (prim_mc == 1 and not is_scoped)
                else (0.90 if is_scoped else (0.42 if prim_mc > 1 else 0.0))
            )
            item = {
                **el,
                "element_id": f"el:{route}:{idx}",
                "route_id": f"route:{route}",
                "page_route": route,
                "source_component": comp_link.get("component_name") if comp_link else None,
                "source_component_id": comp_link.get("component_id") if comp_link else None,
                "confidence": el_conf,
                "ambiguous": prim_mc > 1,
            }
            live_elements_flat.append(item)
            if el.get("tag") == "select" and el.get("select_options") is not None:
                select_controls.append({
                    "page_route": route,
                    "selector": prim_sel,
                    "label": el.get("accessible_name") or el.get("name"),
                    "options": el.get("select_options") or [],
                })

    db_models = static_data.get("db_models") or []
    features = _build_feature_inventory(
        routes_combined=pages_and_routes["combined"],
        components=enriched_components,
        live_elements=live_elements_flat,
        select_controls=select_controls,
        api_endpoints=api_inventory["endpoints"],
        db_models=db_models,
        auth_signals=static_data.get("auth_signals") or [],
    )

    # Enrich Database inventory with connected APIs & Features
    enriched_db_models: List[Dict[str, Any]] = []
    for m in db_models:
        mname = m["name"]
        m_apis = [f"{a['method']} {a['path']}" for a in api_inventory["endpoints"] if mname in (a.get("related_db_models") or [])]
        m_feats = [f["name"] for f in features if mname in (f.get("related_db_models") or [])]
        enriched_db_models.append({
            "model_id": f"model:{mname}",
            "name": mname,
            "orm": m.get("orm"),
            "source_file": m.get("source_file"),
            "fields": m.get("fields") or [],
            "relationships": m.get("relationships") or [],
            "related_apis": m_apis[:20],
            "related_features": m_feats[:10],
        })

    # Limitations structure
    runtime_limitations = list(live_data.get("limitations") or [])
    if not live_data.get("reachable"):
        runtime_limitations.insert(0, live_data.get("error") or "Running application could not be reached.")
    for p in live_data.get("pages") or []:
        if p.get("console_errors"):
            runtime_limitations.append(
                f"Page {p.get('final_route') or p.get('requested_route')} logged {len(p['console_errors'])} console/page error(s)."
            )
    runtime_limitations.append(
        f"Playwright exploration ran strictly read-only GET navigation (mutating requests sent: {api_inventory['mutating_requests_sent']})."
    )

    auth_restricted_routes = [r["route"] for r in pages_and_routes["combined"] if r.get("auth_restricted")]
    failed_routes = [r["route"] for r in pages_and_routes["combined"] if r.get("accessibility_status") in ("failed", "inaccessible")]
    static_only_routes = [r["route"] for r in pages_and_routes["combined"] if r.get("accessibility_status") == "static_only_unvisited"]
    confirmed_features = sum(1 for f in features if f["status"] == "confirmed")

    resolved_name = (project_name_override or "").strip() or static_data.get("project_name") or "Analyzed Project"

    report_data: Dict[str, Any] = {
        "overview": {
            "project_name": resolved_name,
            "detected_package_name": static_data.get("project_name"),
            "description": static_data.get("description"),
            "zip_filename": zip_filename,
            "target_url": target_url,
            "resolved_url": live_data.get("resolved_url", target_url),
            "execution_env": live_data.get("execution_env"),
            "live_reachable": bool(live_data.get("reachable")),
            "framework_summary": static_data.get("framework_summary"),
            "frameworks": static_data.get("frameworks") or [],
            "package_manager": static_data.get("package_manager"),
            "counts": {
                "source_files": static_data.get("total_files", 0),
                "dependencies": len(static_data.get("dependencies") or []),
                "static_routes": len(static_data.get("routes") or []),
                "live_pages": len(live_data.get("pages") or []),
                "routes_explored": pages_and_routes["status_breakdown"].get("explored", 0),
                "routes_auth_required": len(auth_restricted_routes),
                "api_endpoints": len(api_inventory["endpoints"]),
                "apis_verified_live": api_inventory["by_status"].get("verified_live", 0),
                "apis_source_only": api_inventory["by_status"].get("source_only_not_tested", 0),
                "ui_components": len(enriched_components),
                "live_elements": len(live_elements_flat),
                "selectors_total": len(dom_mapping["selectors"]),
                "unique_global_selectors": dom_mapping["unique_global_count"],
                "scoped_unique_selectors": dom_mapping["scoped_unique_count"],
                "unique_selectors": dom_mapping["unique_count"],
                "ambiguous_selectors": dom_mapping["ambiguous_count"],
                "weak_selectors": dom_mapping["weak_count"],
                "unmatched_selectors": dom_mapping["unmatched_count"],
                "db_models": len(enriched_db_models),
                "features_total": len(features),
                "features_confirmed": confirmed_features,
                "select_controls": len(select_controls),
            },
        },
        "match_validation": match_validation,
        "project_structure": {
            "root_normalized": bool(static_data.get("root_normalized")),
            "package_manager": static_data.get("package_manager"),
            "languages": static_data.get("languages") or {},
            "module_breakdown": static_data.get("module_breakdown") or {},
            "folder_tree": static_data.get("folder_tree") or {},
            "key_files": static_data.get("key_files") or [],
            "dependencies": static_data.get("dependencies") or [],
            "scripts": static_data.get("scripts") or {},
            "entry_points": static_data.get("entry_points") or [],
            "environment_files": static_data.get("environment_files") or [],
            "env_var_names": static_data.get("env_var_names") or [],
            "testing_frameworks": static_data.get("testing_frameworks") or [],
            "test_files": static_data.get("test_files") or [],
        },
        "components": enriched_components,
        "pages_and_routes": pages_and_routes,
        "api_inventory": api_inventory,
        "database": {
            "models": enriched_db_models,
        },
        "ui_element_inventory": {
            "static_components": static_data.get("ui_components") or [],
            "static_elements": static_data.get("ui_elements") or [],
            "live_elements": live_elements_flat[:450],
            "select_controls": select_controls,
        },
        "selector_inventory": {
            "selectors": dom_mapping["selectors"],
            "static_testids": static_data.get("static_testids") or [],
            "dynamic_testid_patterns": static_data.get("dynamic_testid_patterns") or [],
            "unique_global_count": dom_mapping["unique_global_count"],
            "scoped_unique_count": dom_mapping["scoped_unique_count"],
            "unique_count": dom_mapping["unique_count"],
            "ambiguous_count": dom_mapping["ambiguous_count"],
            "weak_count": dom_mapping["weak_count"],
            "unmatched_count": dom_mapping["unmatched_count"],
            "unmatched": dom_mapping["unmatched"],
            "source_to_dom_links": dom_mapping["source_to_dom_links"],
        },
        "features_and_functionality": {
            "features": features,
            "db_model_names": [m["name"] for m in enriched_db_models],
            "auth_detected": bool(static_data.get("auth_detected")),
            "auth_signals": static_data.get("auth_signals") or [],
        },
        "analysis_limitations": {
            "evidence": static_data.get("evidence") or [],
            "assumptions": static_data.get("assumptions") or [],
            "static_limitations": static_data.get("limitations") or [],
            "runtime_limitations": list(dict.fromkeys(runtime_limitations)),
            "auth_restricted_routes": auth_restricted_routes,
            "failed_routes": failed_routes,
            "static_only_routes": static_only_routes,
        },
        "metadata": {
            "schema_version": "2.0.0",
            "analyzer_version": "2.0.0",
            "mode": "local_static_and_playwright",
            "ai_calls_used": 0,
            "read_only_enforced": True,
            "mutating_requests_sent": api_inventory["mutating_requests_sent"],
            "generated_at": datetime.now(timezone.utc).isoformat(),
        },
    }

    return report_data

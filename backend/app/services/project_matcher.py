"""
Multi-signal validation comparing uploaded ZIP static analysis with live Playwright exploration.

Determines whether the uploaded source archive and the running web application
actually belong to the same project, producing explicit evidence, conflicts,
missing signals, confidence score, and classification without auto-approving
weak or contradictory matches.
"""
import fnmatch
import re
from typing import Any, Dict, List, Optional, Set


def _tokenize(text: Optional[str]) -> Set[str]:
    if not text:
        return set()
    return {
        tok for tok in re.findall(r"[a-z0-9]+", str(text).lower())
        if len(tok) >= 3 and tok not in {"app", "web", "the", "and", "for", "with", "home", "page", "local", "dev"}
    }


def _norm_route(route: str) -> str:
    r = (route or "").strip().split("?", 1)[0]
    if not r.startswith("/"):
        r = "/" + r
    if len(r) > 1 and r.endswith("/"):
        r = r[:-1]
    return r.lower()


def _route_matches(static_route: str, live_route: str) -> bool:
    sr = _norm_route(static_route)
    lr = _norm_route(live_route)
    if sr == lr:
        return True
    if sr == "*" or sr == "/*":
        return False
    # Match parameterized routes like /products/:id or /products/[id] against /products/1
    if ":" in sr or "[" in sr or "{" in sr:
        pattern = re.sub(r"(:[^/]+|\[[^\]]+\]|\{[^}]+\})", r"[^/]+", re.escape(sr))
        # Unescape the replaced segments properly by rebuilding per segment
        s_parts = sr.strip("/").split("/")
        l_parts = lr.strip("/").split("/")
        if len(s_parts) == len(l_parts):
            for sp, lp in zip(s_parts, l_parts):
                if sp.startswith(":") or (sp.startswith("[") and sp.endswith("]")) or (sp.startswith("{") and sp.endswith("}")):
                    continue
                if sp != lp:
                    return False
            return True
    return False


def _testid_matches_live(
    static_literals: Set[str],
    dynamic_patterns: Set[str],
    live_testids: Set[str],
) -> Set[str]:
    matched: Set[str] = set(static_literals & live_testids)
    for pat in dynamic_patterns:
        for ltid in live_testids:
            if fnmatch.fnmatch(ltid, pat):
                matched.add(ltid)
    return matched


def validate_zip_url_match(
    static_data: Dict[str, Any],
    live_data: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Compare static source analysis against live Playwright exploration and classify match:
    `strong_match` | `partial_match` | `weak_match` | `mismatch` | `unable_to_determine`.
    """
    supporting: List[str] = []
    conflicts: List[str] = []
    missing: List[str] = []
    warnings: List[str] = []
    signals: List[Dict[str, Any]] = []

    if not live_data.get("reachable") or not live_data.get("pages"):
        err = live_data.get("error") or "Running application could not be reached."
        missing.append(f"Live application exploration unavailable: {err}")
        warnings.append("Unable to verify source-to-site match because the live URL could not be inspected.")
        return {
            "match_status": "unable_to_determine",
            "confidence": 0,
            "approved": False,
            "summary": f"Could not validate match against running site: {err}",
            "supporting_evidence": [],
            "conflicting_evidence": [],
            "missing_evidence": missing,
            "warnings": warnings,
            "signals": [{
                "signal": "Live Reachability",
                "status": "missing",
                "detail": err,
                "weight": 0,
            }],
        }

    pages = live_data.get("pages") or []
    score = 0
    hard_conflicts = 0

    # ── Signal 1: HTML <title> / Project Name / Live Headings ─────────────────
    static_titles = [t for t in (static_data.get("html_titles") or []) if t]
    static_name_tokens = _tokenize(static_data.get("project_name")) | _tokenize(static_data.get("readme_title"))
    for st in static_titles:
        static_name_tokens |= _tokenize(st)

    live_titles = [p.get("title", "") for p in pages if p.get("title")]
    live_headings = [h for p in pages for h in (p.get("headings") or [])]
    live_title_tokens: Set[str] = set()
    for lt in live_titles + live_headings[:5]:
        live_title_tokens |= _tokenize(lt)

    if static_name_tokens and live_title_tokens:
        overlap = sorted(static_name_tokens & live_title_tokens)
        exact_title_hit = any(
            st.lower() in lt.lower() or lt.lower() in st.lower()
            for st in static_titles for lt in live_titles
            if st.strip() and lt.strip()
        )
        if exact_title_hit or overlap:
            pts = 25 if exact_title_hit else 18
            score += pts
            detail = (
                f"Static title/name matches live title/headings ({', '.join(overlap[:4]) or static_titles[0]})"
            )
            supporting.append(detail)
            signals.append({"signal": "Title & Brand Identity", "status": "matched", "detail": detail, "weight": pts})
        elif static_titles and live_titles:
            hard_conflicts += 1
            score -= 22
            detail = f"Static <title> ({static_titles[0]!r}) conflicts with live page title ({live_titles[0]!r})."
            conflicts.append(detail)
            signals.append({"signal": "Title & Brand Identity", "status": "conflict", "detail": detail, "weight": -22})
        else:
            missing.append("No shared title/brand keywords found between package/HTML name and live page.")
            signals.append({"signal": "Title & Brand Identity", "status": "missing", "detail": missing[-1], "weight": 0})
    else:
        missing.append("Static HTML title or live page title unavailable for identity comparison.")
        signals.append({"signal": "Title & Brand Identity", "status": "missing", "detail": missing[-1], "weight": 0})

    # ── Signal 2: Routes & Navigation Overlap ────────────────────────────────
    static_routes = [
        r["path"] for r in (static_data.get("routes") or [])
        if r.get("path") and r["path"] not in ("*", "/*")
    ]
    live_routes = list({
        *[p.get("requested_route", "/") for p in pages],
        *[p.get("final_route", "/") for p in pages],
        *(live_data.get("discovered_links") or []),
    })
    non_root_static = [r for r in static_routes if _norm_route(r) != "/"]
    non_root_live = [r for r in live_routes if _norm_route(r) != "/"]

    if non_root_static or non_root_live:
        matched_routes = [
            sr for sr in non_root_static
            if any(_route_matches(sr, lr) for lr in non_root_live)
        ]
        if matched_routes:
            ratio = len(matched_routes) / max(1, min(len(non_root_static), len(non_root_live)))
            pts = 25 if (len(matched_routes) >= 2 or ratio >= 0.5) else 15
            score += pts
            detail = f"{len(matched_routes)} non-root route(s) matched live site: {', '.join(sorted(set(matched_routes))[:5])}"
            supporting.append(detail)
            signals.append({"signal": "Routes & Navigation", "status": "matched", "detail": detail, "weight": pts})
        elif non_root_static and non_root_live:
            hard_conflicts += 1
            score -= 18
            detail = (
                f"Static routes ({', '.join(non_root_static[:4])}) have zero overlap with live navigation routes ({', '.join(non_root_live[:4])})."
            )
            conflicts.append(detail)
            signals.append({"signal": "Routes & Navigation", "status": "conflict", "detail": detail, "weight": -18})
        else:
            missing.append("Insufficient non-root routes on both sides for route comparison.")
            signals.append({"signal": "Routes & Navigation", "status": "missing", "detail": missing[-1], "weight": 0})
    elif static_routes and live_routes:
        # Both are single-page root `/` apps
        score += 10
        detail = "Both ZIP and running site serve the root route '/'."
        supporting.append(detail)
        signals.append({"signal": "Routes & Navigation", "status": "partial", "detail": detail, "weight": 10})
    else:
        missing.append("No static route definitions detected to compare against live pages.")
        signals.append({"signal": "Routes & Navigation", "status": "missing", "detail": missing[-1], "weight": 0})

    # ── Signal 3: UI Selectors (data-testid) & Interactive Controls ──────────
    static_tids = set(static_data.get("static_testids") or [])
    dyn_tids = set(static_data.get("dynamic_testid_patterns") or [])
    live_elements = [el for p in pages for el in (p.get("elements") or [])]
    live_tids = {el["data_testid"] for el in live_elements if el.get("data_testid")}

    matched_tids = _testid_matches_live(static_tids, dyn_tids, live_tids)
    if (static_tids or dyn_tids) and live_tids:
        if matched_tids:
            pts = 30 if len(matched_tids) >= 3 else 20
            score += pts
            detail = f"{len(matched_tids)} data-testid selector(s) from source matched live DOM: {', '.join(sorted(matched_tids)[:5])}"
            supporting.append(detail)
            signals.append({"signal": "UI TestIDs & Components", "status": "matched", "detail": detail, "weight": pts})
        else:
            hard_conflicts += 1
            score -= 22
            detail = (
                f"Source defines {len(static_tids) + len(dyn_tids)} data-testid(s), live DOM has {len(live_tids)}, with 0 shared IDs."
            )
            conflicts.append(detail)
            signals.append({"signal": "UI TestIDs & Components", "status": "conflict", "detail": detail, "weight": -22})
    else:
        # Fall back to button/input label/placeholder comparison
        static_labels = {
            (el.get("label") or el.get("placeholder") or el.get("name") or "").strip().lower()
            for el in (static_data.get("ui_elements") or [])
        } - {""}
        live_labels = {
            (el.get("accessible_name") or el.get("text") or el.get("placeholder") or el.get("name") or "").strip().lower()
            for el in live_elements
        } - {""}
        shared_labels = sorted(static_labels & live_labels)
        if shared_labels:
            pts = 22 if len(shared_labels) >= 3 else 14
            score += pts
            detail = f"{len(shared_labels)} UI control label(s)/placeholder(s) matched live controls: {', '.join(shared_labels[:5])}"
            supporting.append(detail)
            signals.append({"signal": "UI Controls & Labels", "status": "matched", "detail": detail, "weight": pts})
        elif static_labels and live_labels:
            score -= 10
            detail = "No interactive button/input labels matched between source files and live UI."
            conflicts.append(detail)
            signals.append({"signal": "UI Controls & Labels", "status": "conflict", "detail": detail, "weight": -10})
        else:
            missing.append("No matching data-testid attributes or comparable control labels were present on both sides.")
            signals.append({"signal": "UI Controls & Labels", "status": "missing", "detail": missing[-1], "weight": 0})

    # ── Signal 4: API Endpoints (Static vs Live XHR/Fetch) ───────────────────
    static_ep_paths = {
        re.sub(r":[^/]+|\{[^}]+\}", ":param", _norm_route(ep["path"]))
        for ep in (static_data.get("api_endpoints") or [])
        if ep.get("path")
    }
    live_ep_paths = {
        _norm_route(req["path"])
        for req in (live_data.get("observed_api_requests") or [])
        if req.get("path")
    }
    if static_ep_paths and live_ep_paths:
        matched_eps = []
        for lp in live_ep_paths:
            if any(_route_matches(sp, lp) for sp in static_ep_paths):
                matched_eps.append(lp)
        if matched_eps:
            pts = 20 if len(matched_eps) >= 2 else 14
            score += pts
            detail = f"Live XHR/fetch endpoints match source API routes: {', '.join(sorted(matched_eps)[:5])}"
            supporting.append(detail)
            signals.append({"signal": "API Endpoints", "status": "matched", "detail": detail, "weight": pts})
        else:
            hard_conflicts += 1
            score -= 15
            detail = (
                f"Live app called API path(s) ({', '.join(sorted(live_ep_paths)[:3])}) not found in uploaded source endpoints ({', '.join(sorted(static_ep_paths)[:3])})."
            )
            conflicts.append(detail)
            signals.append({"signal": "API Endpoints", "status": "conflict", "detail": detail, "weight": -15})
    else:
        missing.append("Live API traffic or static API route definitions were not observed on both sides.")
        signals.append({"signal": "API Endpoints", "status": "missing", "detail": missing[-1], "weight": 0})

    # ── Signal 5: Frontend Rendering Sanity Check ────────────────────────────
    has_frontend_fw = bool(
        set(static_data.get("frameworks") or []) & {"React", "Vite", "Next.js", "Vue", "Angular", "Svelte", "Astro"}
    ) or bool(static_data.get("html_titles"))
    first_body_len = pages[0].get("body_text_length", 0)
    if not has_frontend_fw and first_body_len > 200 and not static_data.get("routes"):
        score -= 10
        detail = "Uploaded ZIP contains no detectable web UI/routes, whereas the running URL serves a rendered web UI."
        conflicts.append(detail)
        signals.append({"signal": "Application Stack Compatibility", "status": "conflict", "detail": detail, "weight": -10})
    elif live_elements:
        score += 5
        signals.append({
            "signal": "Live DOM Structure",
            "status": "matched",
            "detail": f"Running application rendered {len(live_elements)} interactive element(s) across {len(pages)} explored page(s).",
            "weight": 5,
        })

    confidence = max(0, min(100, score))

    # Strict decision policy: never auto-approve weak, contradictory, or empty matches
    if hard_conflicts >= 2 and confidence < 50:
        match_status = "mismatch"
        approved = False
        summary = "Uploaded source code conflicts with the running application across multiple signals."
    elif len(supporting) == 0 and len(conflicts) > 0:
        match_status = "mismatch"
        approved = False
        summary = "No shared routes, titles, test IDs, or API endpoints matched; running app likely differs from ZIP."
    elif len(supporting) == 0 and len(conflicts) == 0:
        match_status = "unable_to_determine"
        approved = False
        summary = "Insufficient overlapping runtime/source signals to verify whether the ZIP matches the running URL."
    elif confidence >= 70 and hard_conflicts == 0:
        match_status = "strong_match"
        approved = True
        summary = "Uploaded source archive strongly matches the running web application."
    elif confidence >= 45 and hard_conflicts <= 1:
        match_status = "partial_match"
        approved = True
        summary = "Uploaded source archive partially matches the running application; review noted gaps before testing."
    elif confidence >= 20:
        match_status = "weak_match"
        approved = False
        summary = "Match confidence is too weak to auto-approve; verify that the running URL serves this repository."
    else:
        match_status = "mismatch"
        approved = False
        summary = "Uploaded source code does not appear to match the running application."

    if conflicts:
        warnings.extend(conflicts)
    if not approved:
        warnings.append("Auto-approval blocked: confirm source archive vs target URL before proceeding.")

    return {
        "match_status": match_status,
        "confidence": confidence,
        "approved": approved,
        "summary": summary,
        "supporting_evidence": supporting,
        "conflicting_evidence": conflicts,
        "missing_evidence": missing,
        "warnings": list(dict.fromkeys(warnings)),
        "signals": signals,
    }

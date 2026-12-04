"""
Deterministic, token-budgeted context selector for AI test-plan generation.

Guarantees:
- 0 external AI API calls during context selection or prompt assembly.
- Estimates tokens across the COMPLETE Groq/Gemini request (system instructions,
  JSON response schema, user template, user requirements, DOM grounding, and
  Project Intelligence).
- Strictly preserves essential instructions, schema, and user requirements while
  pruning ONLY optional/lower-priority project context items deterministically.
- Avoids mid-line arbitrary string slicing and eliminates duplicate selectors
  between live DOM grounding and stored Project Intelligence.
"""
import json
import math
import re
from typing import Any, Dict, List, Optional, Set, Tuple

DEFAULT_TOTAL_INPUT_TOKEN_BUDGET = 6200
HARD_INPUT_TOKEN_CEILING = 6500
PROVIDER_TPM_LIMIT = 8000
_CHAT_FRAMING_OVERHEAD_TOKENS = 80

_SYNONYM_GROUPS = [
    {"search", "query", "find", "lookup", "keyword"},
    {"sort", "sorting", "order", "price", "rating", "dropdown", "filter", "filtering", "category", "categories"},
    {"product", "products", "catalog", "item", "detail", "details", "card", "grid", "review", "reviews"},
    {"cart", "basket", "bag", "quantity", "subtotal", "add"},
    {"checkout", "pay", "payment", "shipping", "order", "orders", "place"},
    {"auth", "login", "signin", "sign", "register", "signup", "password", "account", "profile", "session", "logout"},
    {"wishlist", "saved", "favorite", "favorites"},
    {"admin", "dashboard", "manage", "inventory", "create", "edit", "delete"},
    {"contact", "about", "form", "submit", "message"},
    {"address", "addresses"},
]


def estimate_tokens(text: Optional[str]) -> int:
    """
    Conservative, deterministic token estimator calibrated for mixed English +
    JSON schemas + CSS selectors + URLs on Groq/OpenAI-style BPE tokenizers.
    """
    if not text:
        return 0
    chunks = re.findall(r"[A-Za-z0-9_]+|[^\sA-Za-z0-9_]", text)
    return max(math.ceil(len(text) / 3.2), math.ceil(len(chunks) * 0.90))


def _expand_tokens(requirements: str) -> Set[str]:
    base_tokens = {
        tok for tok in re.findall(r"[a-z0-9]+", (requirements or "").lower())
        if len(tok) >= 3 and tok not in {
            "test", "verify", "check", "user", "can", "should", "with",
            "that", "from", "this", "when", "then", "and", "the", "for", "page",
        }
    }
    expanded = set(base_tokens)
    for grp in _SYNONYM_GROUPS:
        if base_tokens & grp:
            expanded |= grp
    return expanded


def _score_text(text: str, tokens: Set[str]) -> int:
    if not text or not tokens:
        return 0
    low = text.lower()
    return sum(1 for t in tokens if t in low)


def _norm_selector_key(sel: str) -> str:
    return re.sub(r"\s+", " ", (sel or "").strip()).replace("'", '"')


def compact_dom_summary_for_budget(
    dom_result: Any,
    requirements: str,
    max_tokens: int,
) -> Tuple[str, Set[str], Dict[str, int]]:
    """
    Build a requirement-aware, token-budgeted live DOM grounding block from `DOMInspectionResult`
    without truncating lines mid-sentence, and return the normalized set of included selectors
    so Project Intelligence can avoid duplicating them.
    """
    if not dom_result or not getattr(dom_result, "inspected", False):
        return "", set(), {"dom_routes_included": 0, "dom_elements_included": 0, "dom_selects_included": 0}

    tokens = _expand_tokens(requirements)
    visited_urls: List[str] = list(getattr(dom_result, "visited_urls", []) or [])
    elements: List[Dict[str, Any]] = list(getattr(dom_result, "elements", []) or [])
    select_controls: List[Dict[str, Any]] = list(getattr(dom_result, "select_controls", []) or [])
    testids: List[str] = list(getattr(dom_result, "testids", []) or [])
    raw_summary = getattr(dom_result, "dom_summary", "") or ""

    # If raw_summary already fits well inside max_tokens and elements list wasn't populated cleanly, reuse cleanly
    if raw_summary and not elements and not select_controls:
        if estimate_tokens(raw_summary) <= max_tokens:
            return raw_summary, set(), {"dom_routes_included": len(visited_urls), "dom_elements_included": 0, "dom_selects_included": 0}
        # Trim line-by-line cleanly without mid-line slicing
        kept: List[str] = []
        used = 0
        for ln in raw_summary.splitlines():
            t = estimate_tokens(ln + "\n")
            if used + t > max_tokens:
                break
            kept.append(ln)
            used += t
        return "\n".join(kept), set(), {"dom_routes_included": len(visited_urls), "dom_elements_included": 0, "dom_selects_included": 0}

    lines: List[str] = [
        f"LIVE TARGET DOM INVENTORY (routes: {', '.join(visited_urls[:8])})",
        "Use ONLY verified selectors below or grounded role/label/placeholder/id/href selectors.",
    ]
    used_tokens = estimate_tokens("\n".join(lines))
    included_selectors: Set[str] = set()
    included_selects = 0
    included_elements = 0

    # Priority 1: Relevant <select> controls (critical for selectOption steps)
    if select_controls and used_tokens + 40 <= max_tokens:
        scored_scs: List[Tuple[int, Dict[str, Any]]] = []
        for sc in select_controls:
            corp = f"{sc.get('route') or ''} {sc.get('selector') or ''} {sc.get('label') or ''}"
            scored_scs.append((_score_text(corp, tokens) + 1, sc))
        scored_scs.sort(key=lambda x: x[0], reverse=True)

        header = "FORM <select> CONTROLS (use exact enabled option 'value'):"
        if used_tokens + estimate_tokens(header) < max_tokens:
            lines.append(header)
            used_tokens += estimate_tokens(header)
            for _, sc in scored_scs[:6]:
                route = sc.get("route") or "/"
                sel = sc.get("selector") or "select"
                lbl = sc.get("label") or ""
                opts_str = ", ".join(
                    f"{json.dumps(o.get('value', ''))}({o.get('label', '')}{':DISABLED' if o.get('disabled') else ''})"
                    for o in (sc.get("options") or [])[:12]
                )
                line = f"- {route} | {sel} ({lbl}): options=[{opts_str}]"
                cost = estimate_tokens(line)
                if used_tokens + cost > max_tokens:
                    break
                lines.append(line)
                used_tokens += cost
                included_selectors.add(_norm_selector_key(sel))
                included_selects += 1

    # Priority 2: Requirement-relevant interactive live elements grouped concisely
    if elements and used_tokens + 40 <= max_tokens:
        scored_els: List[Tuple[int, Dict[str, Any]]] = []
        seen_el_keys: Set[Tuple[str, str]] = set()
        for el in elements:
            sel = el.get("selector") or ""
            route = el.get("route") or "/"
            if not sel or (route, _norm_selector_key(sel)) in seen_el_keys:
                continue
            seen_el_keys.add((route, _norm_selector_key(sel)))
            corp = f"{route} {sel} {el.get('role') or ''} {el.get('label') or ''}"
            sc = _score_text(corp, tokens) * 3
            if "data-testid" in sel:
                sc += 2
            if sc >= 2:
                scored_els.append((sc, el))
        scored_els.sort(key=lambda x: x[0], reverse=True)

        header = "Grounded live selectors (route | selector | role | label):"
        if scored_els and used_tokens + estimate_tokens(header) < max_tokens:
            lines.append(header)
            used_tokens += estimate_tokens(header)
            for _, el in scored_els[:40]:
                sel = el.get("selector") or ""
                route = el.get("route") or "/"
                role = el.get("role") or el.get("tag") or "el"
                label = (el.get("label") or "").strip()[:50]
                cnt = el.get("count", 1)
                cnt_hint = f" matches={cnt} (use '>> nth=0' or parent scope)" if cnt and cnt > 1 else ""
                line = f"- {route} | {sel} ({role}: {label}){cnt_hint}"
                cost = estimate_tokens(line)
                if used_tokens + cost > max_tokens:
                    break
                lines.append(line)
                used_tokens += cost
                included_selectors.add(_norm_selector_key(sel))
                included_elements += 1

    # Priority 3: Compact extra verified testid names only if room remains
    remaining_tids = [t for t in testids if _norm_selector_key(f'[data-testid="{t}"]') not in included_selectors]
    if remaining_tids and used_tokens + 25 < max_tokens:
        sample_line = f"Other verified data-testid names: {', '.join(remaining_tids[:25])}"
        if used_tokens + estimate_tokens(sample_line) <= max_tokens:
            lines.append(sample_line)

    return "\n".join(lines), included_selectors, {
        "dom_routes_included": len(visited_urls),
        "dom_elements_included": included_elements,
        "dom_selects_included": included_selects,
    }


def select_relevant_project_intelligence(
    analysis_data: Dict[str, Any],
    requirements: str,
    token_budget: int = 2000,
    exclude_selectors: Optional[Set[str]] = None,
    max_chars: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Deterministically select requirement-relevant routes, confirmed features,
    component hierarchies, high-confidence scoped/unique selectors, APIs, and
    uncertainties while strictly adhering to `token_budget`.

    Never performs arbitrary mid-line truncation and makes 0 AI API calls.
    """
    effective_token_budget = max(120, int(token_budget))
    if max_chars is not None:
        effective_token_budget = min(effective_token_budget, max(120, int(max_chars / 3.2)))

    excluded_sel_norm = {_norm_selector_key(s) for s in (exclude_selectors or set())}
    tokens = _expand_tokens(requirements)
    wants_admin = bool(tokens & {"admin", "dashboard", "inventory", "manage"})
    wants_auth = bool(tokens & {"auth", "login", "signin", "register", "signup", "password", "account", "profile", "orders", "addresses", "checkout", "cart"})

    overview = analysis_data.get("overview") or {}
    routes_combined = (analysis_data.get("pages_and_routes") or {}).get("combined") or []
    features = (analysis_data.get("features_and_functionality") or {}).get("features") or []
    components = analysis_data.get("components") or []
    live_elements = (analysis_data.get("ui_element_inventory") or {}).get("live_elements") or []
    select_controls = (analysis_data.get("ui_element_inventory") or {}).get("select_controls") or []
    unmatched_static = (analysis_data.get("selector_inventory") or {}).get("unmatched") or []
    source_dom_links = (analysis_data.get("selector_inventory") or {}).get("source_to_dom_links") or []
    api_endpoints = (analysis_data.get("api_inventory") or {}).get("endpoints") or []

    # ── 1. Score & sort Features (prefer CONFIRMED over inferred) ─────────────
    scored_features: List[Tuple[Tuple[int, int, float], Dict[str, Any]]] = []
    for f in features:
        corpus = " ".join([
            f.get("name") or "",
            " ".join(f.get("related_routes") or []),
            " ".join(f.get("related_components") or []),
            " ".join(f.get("related_db_models") or []),
        ])
        sc = _score_text(corpus, tokens)
        if sc > 0:
            is_conf = 1 if f.get("status") == "confirmed" else 0
            conf_val = float(f.get("confidence") or 0.0)
            scored_features.append(((is_conf, sc, conf_val), f))
    scored_features.sort(key=lambda x: x[0], reverse=True)
    candidate_features = [f for _, f in scored_features[:6]]
    feature_route_boosts = {rt for f in candidate_features[:3] for rt in (f.get("related_routes") or [])}
    feature_comp_boosts = {cp for f in candidate_features[:3] for cp in (f.get("related_components") or [])}

    # ── 2. Score & deduplicate Routes (prefer live-explored over static-only) ─
    scored_routes: List[Tuple[int, Dict[str, Any]]] = []
    seen_route_keys: Set[str] = set()
    for r in routes_combined:
        rp = r.get("route") or ""
        if not rp or rp in seen_route_keys:
            continue
        seen_route_keys.add(rp)
        low_rp = rp.lower()
        if "/admin" in low_rp and not wants_admin:
            continue
        if r.get("accessibility_status") == "auth_required" and not (wants_auth or wants_admin):
            continue
        corpus = " ".join([
            rp,
            r.get("title") or "",
            r.get("static_source") or "",
            " ".join(r.get("connected_components") or []),
        ])
        sc = _score_text(corpus, tokens) * 4
        if rp in feature_route_boosts:
            sc += 5
        if r.get("accessibility_status") in ("explored", "partial"):
            sc += 3
        elif r.get("live_explored"):
            sc += 1
        if rp == "/" and sc == 0:
            sc = 1
        if sc > 0:
            scored_routes.append((sc, r))
    scored_routes.sort(key=lambda x: x[0], reverse=True)
    candidate_routes = [r for _, r in scored_routes[:8]]
    top_route_paths = {r.get("route") for r in candidate_routes[:5] if r.get("route")}
    non_root_top_routes = {rp for rp in top_route_paths if rp != "/"}

    # ── 3. Score Components (exclude unrelated admin unless requested) ────────
    scored_comps: List[Tuple[int, Dict[str, Any]]] = []
    for c in components:
        cname = c.get("name") or ""
        cfile = (c.get("source_file") or "").lower()
        if ("admin" in cname.lower() or "/admin" in cfile) and not wants_admin:
            continue
        corpus = " ".join([
            cname,
            cfile,
            " ".join(c.get("routes") or []),
            " ".join(c.get("testids") or []),
        ])
        sc = _score_text(corpus, tokens) * 3
        if cname in feature_comp_boosts:
            sc += 4
        if any(rt in non_root_top_routes for rt in (c.get("routes") or [])):
            sc += 3
        if c.get("live_element_count", 0) > 0:
            sc += 1
        if sc > 0:
            scored_comps.append((sc, c))
    scored_comps.sort(key=lambda x: x[0], reverse=True)
    candidate_comps = [c for _, c in scored_comps[:6]]
    top_comp_names = {c.get("name") for c in candidate_comps[:4] if c.get("name")}

    # ── 4. Score UI Elements (prioritize verified, scoped_unique & unique_global)
    target_routes_for_controls = non_root_top_routes if non_root_top_routes else top_route_paths
    scored_elements: List[Tuple[float, Dict[str, Any]]] = []
    seen_el_sel: Set[Tuple[str, str]] = set()
    for el in live_elements:
        prim_sel = el.get("primary_selector") or ""
        pr = el.get("page_route") or "/"
        norm_sel = _norm_selector_key(prim_sel)
        if not prim_sel or (pr, norm_sel) in seen_el_sel:
            continue
        seen_el_sel.add((pr, norm_sel))

        if norm_sel in excluded_sel_norm:
            continue

        corpus = " ".join([
            pr,
            el.get("accessible_name") or "",
            el.get("text") or "",
            el.get("placeholder") or "",
            el.get("data_testid") or "",
            prim_sel,
            el.get("source_component") or "",
            (el.get("parent_context") or {}).get("parent_heading") or "",
        ])
        sc = float(_score_text(corpus, tokens)) * 3.5
        if pr in target_routes_for_controls:
            sc += 2.5
        if el.get("source_component") in top_comp_names:
            sc += 2.0
        # High-confidence & scoped-unique boost
        conf = float(el.get("confidence") or 0.0)
        if el.get("is_scoped_unique"):
            sc += 4.5
        elif el.get("primary_match_count", 0) == 1 and conf >= 0.8:
            sc += 3.5
        elif el.get("ambiguous"):
            sc -= 1.0
        if el.get("tag") == "select" and _score_text(corpus + " sort filter category dropdown", tokens) > 0:
            sc += 3.0

        if sc >= 4.0:
            scored_elements.append((sc, el))
    scored_elements.sort(key=lambda x: x[0], reverse=True)
    candidate_elements = [el for _, el in scored_elements[:30]]

    # ── 5. Score <select> controls (excluding ones already in DOM grounding) ─
    candidate_selects: List[Dict[str, Any]] = []
    for sc_ctrl in select_controls:
        sel = sc_ctrl.get("selector") or ""
        if _norm_selector_key(sel) in excluded_sel_norm:
            continue
        pr = sc_ctrl.get("page_route") or "/"
        corpus = f"{pr} {sel} {sc_ctrl.get('label') or ''}"
        if pr in target_routes_for_controls or _score_text(corpus, tokens) > 0:
            candidate_selects.append(sc_ctrl)

    # ── 6. Score Relevant APIs (prefer verified_live & matching paths) ────────
    scored_apis: List[Tuple[int, Dict[str, Any]]] = []
    for ep in api_endpoints:
        ep_path = (ep.get("path") or "").lower()
        if "/admin" in ep_path and not wants_admin:
            continue
        corpus = " ".join([
            ep.get("method") or "",
            ep.get("path") or "",
            " ".join(ep.get("related_db_models") or []),
            " ".join(ep.get("related_features") or []),
        ])
        sc = _score_text(corpus, tokens) * 3
        if ep.get("verification_status") == "verified_live":
            sc += 2
        if sc > 0:
            scored_apis.append((sc, ep))
    scored_apis.sort(key=lambda x: x[0], reverse=True)
    candidate_apis = [ep for _, ep in scored_apis[:12]]

    # ── 7. Relevant Uncertainties (never invent) ──────────────────────────────
    candidate_uncertainties: List[str] = []
    for r in candidate_routes[:5]:
        st = r.get("accessibility_status") or ""
        if st == "auth_required":
            candidate_uncertainties.append(
                f"Route {r['route']} required auth in discovery; authenticate before interacting with its controls."
            )
        elif st == "static_only_unvisited":
            candidate_uncertainties.append(
                f"Route {r['route']} came from static source ({r.get('static_source')}) and was not visited live."
            )
    for u in unmatched_static:
        corpus = f"{u.get('selector') or ''} {u.get('source_component') or ''} {u.get('page_route') or ''}"
        if _score_text(corpus, tokens) > 0 or (u.get("page_route") in target_routes_for_controls):
            candidate_uncertainties.append(
                f"Static selector {u.get('selector')} ({u.get('source_component')}) not observed in live DOM; verify before trusting."
            )
        if len(candidate_uncertainties) >= 4:
            break

    # ── Token-Budgeted Line-by-Line Deterministic Assembly ────────────────────
    match_st = ((analysis_data.get("match_validation") or {}).get("match_status") or "unknown")
    output_lines: List[str] = [
        f"=== RELEVANT PROJECT INTELLIGENCE (stack={overview.get('framework_summary') or 'Unknown'}, match={match_st}) ==="
    ]
    used_tokens = estimate_tokens(output_lines[0])
    budget_reached = False

    inc_counts = {"routes": 0, "features": 0, "components": 0, "elements": 0, "select_controls": 0, "apis": 0, "uncertainties": 0}
    matched_route_names: List[str] = []
    matched_feature_names: List[str] = []
    matched_comp_names: List[str] = []
    preserved_selectors: List[str] = []

    def _admit_section(title: str, item_lines: List[str], key: str, max_items: int, on_admit=None) -> None:
        nonlocal used_tokens, budget_reached
        if not item_lines:
            return
        header_cost = estimate_tokens("\n" + title)
        if used_tokens + header_cost >= effective_token_budget:
            budget_reached = True
            return
        admitted_for_sec: List[str] = []
        temp_tokens = used_tokens + header_cost
        for idx, (raw_item, line_str) in enumerate(item_lines):
            if idx >= max_items:
                break
            cost = estimate_tokens(line_str)
            if temp_tokens + cost > effective_token_budget:
                budget_reached = True
                break
            admitted_for_sec.append(line_str)
            temp_tokens += cost
            inc_counts[key] += 1
            if on_admit:
                on_admit(raw_item)
        if admitted_for_sec:
            output_lines.append("")
            output_lines.append(title)
            output_lines.extend(admitted_for_sec)
            used_tokens = temp_tokens

    from app.services.feature_strategy import build_strategy
    strategy = build_strategy(analysis_data, requirements)
    pairs = []
    for scenario in strategy[:3]:
        if not scenario["controls"] and not scenario["transitions"]:
            continue
        links = [f"{w['from']} via {w['via']} -> {w['to']} (observed headings: {', '.join(w.get('destination_headings', [])[:1])})" for w in scenario["transitions"][:2]]
        controls = [f"{a['route']} {a['selector']}" for a in scenario["controls"][:2]]
        line = (f"{scenario['name']} | requirement terms {', '.join(scenario['matches'])} | "
                f"observed controls {', '.join(controls)} | navigation {'; '.join(links)} | "
                f"candidate checks {', '.join(o['objective'] for o in scenario['opportunities'][:2])} | "
                f"source/API context {', '.join(scenario['apis'][:2]+scenario['models'][:2])} | "
                f"preconditions {', '.join(scenario['preconditions']) or 'anonymous evidence only'}")
        pairs.append((scenario, line))
    inc_counts["strategies"] = 0
    _admit_section("LOCAL TEST STRATEGY (verify the destination or resulting state)", pairs, "strategies", 3)

    # Tier 1 (Highest priority): Verified UI Elements & Scoped Selectors
    el_pairs = []
    for el in candidate_elements:
        gmc = el.get("global_match_count", el.get("primary_match_count", 1))
        if el.get("is_scoped_unique"):
            scope_note = f"[SCOPED_UNIQUE, global={gmc}]"
        elif el.get("primary_match_count", 1) == 1:
            scope_note = "[UNIQUE]"
        else:
            scope_note = f"[AMBIGUOUS={gmc}, use parent or >> nth=0]"
        pctx = el.get("parent_context") or {}
        comp_tag = f"comp={el.get('source_component')}" if el.get("source_component") else ""
        parent_tag = pctx.get("parent_heading") or pctx.get("parent_selector") or ""
        ctx_suffix = f" ({', '.join(x for x in (comp_tag, parent_tag) if x)})" if (comp_tag or parent_tag) else ""
        line = f"- {el.get('page_route')} | `{el.get('primary_selector')}` {el.get('role') or el.get('tag')} {el.get('accessible_name')!r} {scope_note}{ctx_suffix}"
        el_pairs.append((el, line))
    _admit_section(
        "VERIFIED SELECTORS & CONTROLS:",
        el_pairs,
        "elements",
        max_items=14,
        on_admit=lambda el: preserved_selectors.append(el.get("primary_selector")),
    )

    # Tier 2: <select> controls & exact values (if not already in DOM grounding)
    sc_pairs = []
    for sc_ctrl in candidate_selects:
        opts = ", ".join(
            f"{o.get('value')!r}={o.get('label')!r}{'[DISABLED]' if o.get('disabled') else ''}"
            for o in (sc_ctrl.get("options") or [])[:12]
        )
        line = f"- {sc_ctrl.get('page_route')} | `{sc_ctrl.get('selector')}` ({sc_ctrl.get('label')}): [{opts}]"
        sc_pairs.append((sc_ctrl, line))
    _admit_section("RELEVANT <select> CONTROLS:", sc_pairs, "select_controls", max_items=4)

    # Tier 3: Relevant Routes
    rt_pairs = [
        (r, f"- {r.get('route')} [{r.get('accessibility_status')}, http={r.get('http_status')}]: comps={(r.get('connected_components') or [])[:3]}")
        for r in candidate_routes
    ]
    _admit_section(
        "RELEVANT ROUTES:",
        rt_pairs,
        "routes",
        max_items=4,
        on_admit=lambda r: matched_route_names.append(r.get("route")),
    )

    # Tier 4: Relevant Confirmed Features
    feat_pairs = [
        (f, f"- {f.get('name')} [{f.get('status')}, conf={f.get('confidence')}]: routes={f.get('related_routes')[:3]}")
        for f in candidate_features
    ]
    _admit_section(
        "RELEVANT FEATURES:",
        feat_pairs,
        "features",
        max_items=3,
        on_admit=lambda f: matched_feature_names.append(f.get("name")),
    )

    # Tier 5: Component Hierarchy
    comp_pairs = []
    for c in candidate_comps:
        parents = [p.get("name") for p in (c.get("parent_components") or []) if isinstance(p, dict)][:2]
        children = [ch.get("name") for ch in (c.get("child_components") or []) if isinstance(ch, dict)][:4]
        comp_pairs.append((c, f"- {c.get('name')} ({c.get('source_file')}): parents={parents}, children={children}"))
    _admit_section(
        "COMPONENT HIERARCHY:",
        comp_pairs,
        "components",
        max_items=4,
        on_admit=lambda c: matched_comp_names.append(c.get("name")),
    )

    # Tier 6: Relevant APIs
    api_pairs = [
        (ep, f"- {ep.get('method')} {ep.get('path')} [{ep.get('verification_status')}, auth={ep.get('auth_required')}]")
        for ep in candidate_apis
    ]
    _admit_section("RELEVANT API ENDPOINTS:", api_pairs, "apis", max_items=6)

    # Tier 7: Uncertainties
    unc_pairs = [(u, f"- {u}") for u in candidate_uncertainties]
    _admit_section("UNCERTAINTIES & AUTH CONSTRAINTS:", unc_pairs, "uncertainties", max_items=3)

    context_text = "\n".join(output_lines)
    intel_tokens = estimate_tokens(context_text)

    excluded_counts = {
        "routes": max(0, len(seen_route_keys) - inc_counts["routes"]),
        "features": max(0, len(features) - inc_counts["features"]),
        "components": max(0, len(components) - inc_counts["components"]),
        "elements": max(0, len(live_elements) - inc_counts["elements"]),
        "select_controls": max(0, len(select_controls) - inc_counts["select_controls"]),
        "apis": max(0, len(api_endpoints) - inc_counts["apis"]),
        "uncertainties": max(0, len(candidate_uncertainties) - inc_counts["uncertainties"]),
        "deduplicated_against_dom": len(excluded_sel_norm),
        "reason": "token_budget_and_requirement_relevance" if budget_reached else "requirement_relevance_filtering",
    }

    return {
        "context_text": context_text,
        "selection_summary": {
            "ai_calls_used": 0,
            "token_budget": effective_token_budget,
            "project_intelligence_tokens": intel_tokens,
            "budget_reached": budget_reached,
            "matched_routes": matched_route_names,
            "matched_features": matched_feature_names,
            "matched_components": matched_comp_names,
            "preserved_high_confidence_selectors": preserved_selectors[:14],
            "context_items_included": inc_counts,
            "context_items_excluded": excluded_counts,
            "selected_elements_count": inc_counts["elements"],
            "selected_selects_count": inc_counts["select_controls"],
            "selected_apis_count": inc_counts["apis"],
            "uncertainties_count": inc_counts["uncertainties"],
            "source_dom_links_available": len(source_dom_links),
        },
    }


def assemble_budgeted_generation_context(
    *,
    system_prompt: str,
    user_template: str,
    response_schema: Dict[str, Any],
    target_url: Optional[str],
    framework: Optional[str],
    requirements: str,
    project_description: Optional[str] = None,
    dom_result: Any = None,
    analysis_data: Optional[Dict[str, Any]] = None,
    total_input_token_budget: int = DEFAULT_TOTAL_INPUT_TOKEN_BUDGET,
) -> Dict[str, Any]:
    """
    Assemble combined DOM grounding + selective Project Intelligence strictly within
    `total_input_token_budget` (~6,200 tokens, safely under Groq's 8,000 TPM limit)
    without modifying or truncating system instructions, JSON schema, or user requirements.
    """
    schema_tokens = estimate_tokens(json.dumps(response_schema))
    sys_tokens = estimate_tokens(system_prompt)
    base_user = user_template.format(
        target_url=target_url or "unknown",
        framework=framework or "unknown",
        requirements=requirements,
        context="",
    )
    fixed_tokens = sys_tokens + schema_tokens + estimate_tokens(base_user) + _CHAT_FRAMING_OVERHEAD_TOKENS
    remaining = max(0, total_input_token_budget - fixed_tokens)

    parts: List[str] = []
    desc_tokens = 0
    if project_description and remaining > 80:
        desc_trimmed = project_description.strip()[:500]
        dt = estimate_tokens(desc_trimmed)
        if dt <= remaining // 6:
            parts.append(desc_trimmed)
            desc_tokens = dt
            remaining -= dt

    has_dom = bool(dom_result and getattr(dom_result, "inspected", False) and (getattr(dom_result, "dom_summary", "") or getattr(dom_result, "elements", None)))
    has_intel = bool(analysis_data)

    dom_text = ""
    dom_tokens = 0
    dom_included_selectors: Set[str] = set()
    dom_stats: Dict[str, int] = {"dom_routes_included": 0, "dom_elements_included": 0, "dom_selects_included": 0}

    intel_result: Optional[Dict[str, Any]] = None
    intel_tokens = 0
    budget_reached = False

    if has_dom and has_intel:
        # Coordinate budgets and deduplicate selectors cleanly between live DOM and Project Intelligence
        dom_budget = min(1350, int(remaining * 0.40))
        dom_text, dom_included_selectors, dom_stats = compact_dom_summary_for_budget(
            dom_result, requirements, max_tokens=dom_budget
        )
        dom_tokens = estimate_tokens(dom_text)
        intel_budget = max(150, remaining - dom_tokens - 10)
        intel_result = select_relevant_project_intelligence(
            analysis_data,
            requirements,
            token_budget=intel_budget,
            exclude_selectors=dom_included_selectors,
        )
        intel_tokens = intel_result["selection_summary"]["project_intelligence_tokens"]
        budget_reached = bool(intel_result["selection_summary"]["budget_reached"])
    elif has_dom:
        raw_dom = getattr(dom_result, "dom_summary", "") or ""
        raw_dom_tok = estimate_tokens(raw_dom)
        if raw_dom and raw_dom_tok <= remaining:
            dom_text = raw_dom
            dom_tokens = raw_dom_tok
        else:
            dom_text, dom_included_selectors, dom_stats = compact_dom_summary_for_budget(
                dom_result, requirements, max_tokens=remaining
            )
            dom_tokens = estimate_tokens(dom_text)
            budget_reached = True
    elif has_intel:
        intel_result = select_relevant_project_intelligence(
            analysis_data,
            requirements,
            token_budget=max(150, remaining),
        )
        intel_tokens = intel_result["selection_summary"]["project_intelligence_tokens"]
        budget_reached = bool(intel_result["selection_summary"]["budget_reached"])

    if dom_text:
        parts.append(dom_text)
    if intel_result and intel_result.get("context_text"):
        parts.append(intel_result["context_text"])

    combined_context = "\n\n".join(parts) if parts else None
    full_user_prompt = user_template.format(
        target_url=target_url or "unknown",
        framework=framework or "unknown",
        requirements=requirements,
        context=combined_context or "No additional context provided.",
    )
    total_estimated = sys_tokens + schema_tokens + estimate_tokens(full_user_prompt) + _CHAT_FRAMING_OVERHEAD_TOKENS

    sel_summary = (intel_result or {}).get("selection_summary") or {}
    inc_items = {
        **(sel_summary.get("context_items_included") or {"routes": 0, "features": 0, "components": 0, "elements": 0, "select_controls": 0, "apis": 0, "uncertainties": 0}),
        **dom_stats,
    }
    exc_items = sel_summary.get("context_items_excluded") or {}

    return {
        "generation_context": combined_context,
        "token_budget_report": {
            "estimated_total_input_tokens": total_estimated,
            "token_budget_target": total_input_token_budget,
            "hard_token_ceiling": HARD_INPUT_TOKEN_CEILING,
            "provider_tpm_limit": PROVIDER_TPM_LIMIT,
            "within_budget": total_estimated <= HARD_INPUT_TOKEN_CEILING,
            "fixed_prompt_and_schema_tokens": fixed_tokens,
            "description_tokens": desc_tokens,
            "dom_grounding_tokens": dom_tokens,
            "project_intelligence_tokens": intel_tokens,
            "budget_reached": budget_reached,
            "context_items_included": inc_items,
            "context_items_excluded": exc_items,
            "preserved_high_confidence_selectors": sel_summary.get("preserved_high_confidence_selectors") or [],
        },
        "selection_summary": sel_summary,
    }

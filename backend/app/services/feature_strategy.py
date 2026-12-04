"""Local route, control and workflow evidence used by analysis and plan generation."""
import re
from collections import defaultdict
from urllib.parse import urlsplit


def words(value):
    return set(re.findall(r"[a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", str(value)).lower()))


def discover_features(routes, components, elements, endpoints):
    """Join rendering evidence on routes and API observations on method and pathname."""
    by_route = defaultdict(list)
    for el in elements:
        by_route[el["page_route"]].append(el)
    destination_pages = {p["route"]: p for p in routes if p.get("live_explored") and p.get("route") == p.get("final_route") and not p.get("auth_restricted")}
    groups = defaultdict(list)
    for page in routes:
        groups[page.get("static_pattern") or page["route"]].append(page)
    features = []
    capabilities = {}
    source_controls = {c["component_id"]: c.get("control_contracts", {}) for c in components}
    source_files = {c["component_id"]: c["source_file"] for c in components}
    for pattern, pages in groups.items():
        paths = {page["route"] for page in pages}
        source = next((p for p in pages if p.get("component")), pages[0])
        name = pattern.strip("/").replace("/", " ").replace("-", " ").title() or "Homepage"
        rendered = [p for p in pages if p.get("live_explored") and not p.get("auth_restricted")
                    and p.get("accessibility_status") in ("explored", "partial") and p.get("final_route") == p["route"]]
        controls = [el for p in rendered for el in by_route[p["route"]] if el.get("visible", True)]
        linked_components = {el["source_component"] for el in controls if el.get("source_component")}
        if source.get("component"):
            linked_components.add(source["component"])
        observed = {(req.get("method"), req.get("pathname") or urlsplit(req.get("path") or "").path)
                    for p in rendered for req in p.get("api_calls", []) if isinstance(req, dict)}
        apis = [ep for ep in endpoints if any(
            method == ep["method"] and route_match(ep["path"], path) for method, path in observed
        ) or any(c.get("component") == source.get("component") and source.get("component")
                 for c in ep.get("frontend_callers", []))]
        for ep in apis:
            ep["related_features"].append(name)
        actions, workflows = [], []
        seen = set()
        for el in controls:
            selector = el.get("primary_selector")
            if not selector or (el["page_route"], selector) in seen:
                continue
            seen.add((el["page_route"], selector))
            action = {"route": el["page_route"], "selector": selector, "control": el.get("accessible_name")
                      or el.get("label") or el.get("data_testid") or el.get("tag"),
                      "role": el.get("role") or el.get("tag"), "component": el.get("source_component"),
                      "evidence": el["element_id"], "unique": el.get("primary_match_count") == 1,
                      "section": (el.get("parent_context") or {}).get("parent_heading")}
            cid = el.get("source_component_id")
            if el.get("form_index") is not None:
                action["form_index"] = el["form_index"]
                action["submits_form"] = bool(el.get("submits_form"))
            contract = source_controls.get(cid, {}).get(el.get("data_testid"))
            if contract:
                action["source_event"] = contract
                key = (cid, el["data_testid"])
                capabilities.setdefault(key, []).append(action)
            actions.append(action)
            href = el.get("href") or ""
            if href.startswith("/") and not href.startswith("//") and href != el["page_route"]:
                workflows.append({"from": el["page_route"], "via": selector, "to": href,
                                  "label": action["control"], "evidence": el["element_id"]})
        opportunities = []
        for el in controls:
            if el.get("tag") == "select" and el.get("select_options"):
                opts = [o.get("value") for o in el["select_options"] if not o.get("disabled")]
                opportunities.append({"objective": "Change " + (el.get("accessible_name") or el.get("data_testid") or "selection"),
                    "category": "state transition", "data": opts[:8], "evidence": el["element_id"],
                    "expected": "Verify the downstream state specified for this control; its options alone do not establish that outcome."})
            if el.get("constraints"):
                opportunities.append({"objective": "Check declared form constraints", "category": "boundary",
                    "data": el["constraints"], "evidence": el["element_id"], "expected": "Browser input validity follows the declared constraint."})
            if el.get("role") in ("button","textbox","combobox") and not el.get("accessible_name"):
                opportunities.append({"objective": "Review accessible name", "category": "accessibility",
                    "data": el.get("primary_selector"), "evidence": el["element_id"], "expected": "An interactive control has a discernible name."})
        for w in workflows:
            page = destination_pages.get(urlsplit(w["to"]).path)
            w["destination_headings"] = (page or {}).get("headings", [])[:3]
        guards = sorted({g for page in pages for g in page.get("guard_evidence", [])})
        if guards or any(p.get("auth_restricted") for p in pages):
            opportunities.append({"objective": "Review the documented access policy and approved role fixtures",
                "category": "access policy review", "evidence": source.get("static_source") or pattern,
                "data": guards, "expected": "Role and ownership enforcement require separate reviewed evidence."})
        confirmed = bool(rendered and source.get("static_source") and controls)
        evidence = [f"Source route {pattern} in {source['static_source']}" ] if source.get("static_source") else []
        evidence += [f"Rendered {p['route']} (HTTP {p.get('http_status')})" for p in rendered]
        gaps = ["Business outcomes require an assertion after interaction."]
        if not rendered:
            gaps.append("Anonymous discovery did not observe the requested page rendered.")
        if ":" in pattern:
            gaps.append("Dynamic instances were sampled.")
        features.append({"feature_id": "route:" + pattern, "name": name, "description": " / ".join(
            dict.fromkeys(h for p in rendered for h in p.get("headings", []) if h))[:280],
            "status": "confirmed" if confirmed else "inferred", "confidence": .9 if confirmed else .5,
            "confidence_tier": "high" if confirmed else "medium", "related_routes": sorted(paths | {pattern}),
            "related_components": sorted(linked_components), "related_apis": [e["method"]+" "+e["path"] for e in apis],
            "related_db_models": sorted({m for ep in apis for m in ep.get("related_db_models", [])}),
            "preconditions": ["Authenticated session required"] if any(p.get("auth_restricted") for p in pages) else [],
            "actions": actions, "workflows": workflows, "opportunities": opportunities, "guards": guards, "evidence": evidence, "gaps": gaps})
    pages_by_route = {r: f for f in features for r in f["related_routes"]}
    for (cid, testid), actions in capabilities.items():
        action = actions[0]
        contract = action["source_event"]
        routes = sorted({a["route"] for a in actions})
        keys = contract["query_keys_in_handler"]
        name = testid.replace("-", " ").replace("_", " ").capitalize()
        source = f"{source_files[cid]}:{contract['source_line']}"
        effects = ["Inspect the resulting URL parameter " + key for key in keys]
        features.append({"feature_id": f"control:{cid}:{testid}", "name": name, "status": "confirmed",
            "description": f"{name} handles {', '.join(contract['events'])} in {action['component']}.",
            "confidence": .9, "confidence_tier": "high", "related_routes": routes,
            "related_components": [action["component"]], "related_apis": [], "related_db_models": [],
            "preconditions": [], "actions": actions, "workflows": [], "evidence": [source, action["evidence"]],
            "gaps": ["Handler availability observed; business effect requires execution."],
            "opportunities": [{"objective": effect, "category": "state transition", "expected": effect,
                               "data": keys, "evidence": source} for effect in effects],
            "context_features": list(dict.fromkeys(pages_by_route[r]["feature_id"] for r in routes))})
    return features


def route_match(pattern, path):
    left, right = pattern.split("?")[0].strip("/").split("/"), path.strip("/").split("/")
    return len(left) == len(right) and all(a == b or (bool(b) and a.startswith((":", "{"))) for a,b in zip(left,right))


def build_strategy(data, requirements):
    tokens = words(requirements) - {"test", "a", "the", "and", "on", "in", "to", "for", "verify", "page", "with"}
    features = (data.get("features_and_functionality") or {}).get("features", [])
    ranked = []
    for f in features:
        identity = words(" ".join([f["name"], *f.get("related_routes", []), *f.get("related_components", [])]))
        actions = sorted(f.get("actions", []), key=lambda a: -len(tokens & words(str(a.get("control") or "") + " " + a["selector"])))
        matched = tokens & (identity | set().union(*(words(a["control"]) for a in actions)))
        score = 3*len(tokens & identity) + len(matched)
        if score:
            score += int(f.get("status") == "confirmed") + int(bool(f.get("opportunities")))

        if not score:
            continue
        workflows = sorted(f.get("workflows", []), key=lambda w: -len(tokens & words(str(w.get("label") or "")+" "+w["to"])))
        ranked.append((score, {"feature": f.get("feature_id") or f["name"], "name": f["name"], "matches": sorted(matched),
            "routes": f["related_routes"][:5], "components": f.get("related_components", [])[:6],
            "apis": f.get("related_apis", [])[:5], "models": f.get("related_db_models", [])[:5],
            "preconditions": f.get("preconditions", []), "gaps": f.get("gaps", [])[:2],
            "opportunities": f.get("opportunities", [])[:4],
            "controls": [a for a in actions if a["unique"]][:5], "transitions": workflows[:3],
            "evidence": f.get("evidence", [])[:3]}))
    return [s for _,s in sorted(ranked, key=lambda pair: (-pair[0],pair[1]["feature"]))[:8]]

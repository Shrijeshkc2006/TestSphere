"""Assess generated UI plans locally. Findings refer to executable step orders."""
from collections import Counter, defaultdict
import re
from urllib.parse import urljoin, urlsplit

from app.services.feature_strategy import route_match, words


def selector_key(value):
    return re.sub(r"""\[([\w-]+)=(['"])(.*?)\2\]""", r"[\1=\3]", (value or "").strip())


def remove_redundant_assertion_waits(plan):
    """The executor already waits for these assertions in the same scenario."""
    removed = []
    keep = []
    for index, step in enumerate(plan.steps):
        following = plan.steps[index + 1] if index + 1 < len(plan.steps) else None
        if (step.action_type == "wait" and not step.selector and following
                and following.action_type in {"assert_text", "assert_url", "assert_visible"}
                and following.test_case_id == step.test_case_id
                and (step.test_case_id or len(plan.test_cases) == 1)):
            removed.append({"original_order": step.order, "case": step.test_case_id, "title": step.title})
        else:
            keep.append(step)
    if removed:
        plan.steps = keep
        for order, step in enumerate(keep, 1):
            step.order = order
        for case in plan.test_cases:
            members = [s.title for s in keep if s.test_case_id == case.id or
                       (not s.test_case_id and len(plan.test_cases) == 1)]
            if members:
                case.steps = members
        plan.execution_metadata["total_steps"] = len(keep)
        plan.execution_metadata["removed_assertion_waits"] = removed
    return removed


def ground_declared_links(plan, data, target):
    """Disambiguate only a literal href with one unique observed link named in the step."""
    links = defaultdict(dict)
    for feat in (data.get("features_and_functionality") or {}).get("features", []):
        unique = {(a["route"], a["selector"]) for a in feat.get("actions", []) if a.get("unique")}
        for edge in feat.get("workflows", []):
            links[edge["from"]][selector_key(edge["via"])] = (edge, (edge["from"], edge["via"]) in unique)
    current = {}
    changes = []
    for step in plan.steps:
        cid = step.test_case_id
        if step.action_type == "navigate":
            current[cid] = urlsplit(urljoin(target or "", step.value or "")).path or "/"
        elif step.action_type == "click":
            route = current.get(cid)
            local = links.get(route, {})
            key = selector_key(step.selector)
            entry = local.get(key)
            href = re.fullmatch(r"a\[href=([^\]]+)\]", key)
            if href and (not entry or not entry[1]):
                intent = " ".join((step.title, step.description or "")).casefold()
                matches = [e for e, unique in local.values() if unique and e["to"] == href[1]
                           and e.get("label") and re.search(r"(?<!\w)"+re.escape(e["label"].casefold())+r"(?!\w)", intent)]
                if len(matches) == 1:
                    edge = matches[0]
                    changes.append({"step":step.order, "route":route, "original":step.selector,
                                    "selector":edge["via"], "evidence":edge["evidence"]})
                    step.selector = edge["via"]
                    entry = local[selector_key(step.selector)]
            current[cid] = urlsplit(entry[0]["to"]).path if entry else None
    return changes


def assess_plan(plan, data, dom, target, requirements):
    inventory = (data.get("ui_element_inventory") or {}).get("live_elements", [])
    pages = (data.get("pages_and_routes") or {}).get("combined", [])
    routes = {p["route"] for p in pages}
    routes.update(urlsplit(url).path or "/" for url in getattr(dom, "visited_urls", []))
    locators = defaultdict(dict)
    for el in [*getattr(dom, "elements", []), *inventory]:
        route = el.get("page_route") or el.get("route")
        sel = selector_key(el.get("primary_selector") or el.get("selector"))
        if route and sel:
            locators[route][sel] = el
    features = (data.get("features_and_functionality") or {}).get("features", [])
    clauses = [c.strip() for c in re.split(r"[;\n]|(?<=[.!?])\s+", requirements or "") if c.strip()]
    observed_edges = {(w["from"], selector_key(w["via"]), w["to"])
                      for f in features for w in f.get("workflows", [])}
    groups = defaultdict(list)
    declared = {tc.id: tc for tc in plan.test_cases}
    issues, cases, seen = [], [], set()
    totals = Counter()
    for index, step in enumerate(plan.steps):
        cid = step.test_case_id
        if cid is None and len(declared) == 1:
            cid = next(iter(declared))
        if cid is None and len(declared) == len(plan.steps):
            cid = plan.test_cases[index].id
        groups[cid].append(step)
    def issue(code, cid, message, order=None, severity="warning"):
        issues.append(dict(code=code, case=cid, step=order, message=message, severity=severity))

    for cid, steps in groups.items():
        tc = declared.get(cid)
        if not tc:
            issue("case_reference", cid, "Step group has no corresponding case.", severity="error")
        current = None
        touched, used_controls, assertions, signatures, supported = set(), set(), [], [], []
        transitions = []
        last_action = 0
        last_selector = None
        edited_field = None
        for step in steps:
            kind, sel = step.action_type, selector_key(step.selector)
            signature = (kind, sel, step.value, step.assertion)
            if signatures and signatures[-1] == signature:
                issue("repeated_step", cid, "Adjacent executable steps are identical.", step.order)
            signatures.append(signature)
            if kind == "navigate":
                edited_field = None
                if not (step.value or "").strip():
                    issue("missing_destination", cid, "Specify the destination for this navigation.", step.order, "block")
                parsed = urlsplit(urljoin(target or "", step.value or ""))
                current = parsed.path or "/"
                if target and (parsed.scheme, parsed.netloc) != (urlsplit(target).scheme, urlsplit(target).netloc):
                    issue("target_scope", cid, "Navigation leaves the configured target.", step.order, "error")
                if routes and not any(route_match(r, current) for r in routes):
                    issue("unknown_route", cid, f"No route evidence for {current}.", step.order)
            if current:
                touched.add(current)
            evidence = locators.get(current, {}).get(sel) if sel else None
            if kind == "fill":
                edited_field = evidence
            elif kind == "click":
                if (edited_field and evidence and evidence.get("submits_form")
                        and "form_index" in edited_field and edited_field["form_index"] != evidence.get("form_index")):
                    issue("unrelated_form_submit", cid, "The submitted form does not own the field just edited. Check the selected controls.", step.order, "block")
                edited_field = None
            if sel:
                totals["selectors"] += 1
                if evidence:
                    used_controls.add((current, sel))
                    totals["grounded_selectors"] += 1
                    if evidence.get("primary_match_count", evidence.get("count", 1)) > 1:
                        issue("ambiguous", cid, "Selector has multiple observed matches.", step.order)
                elif locators:
                    issue("unverified_selector", cid, "No exact selector match on the established route.", step.order)
            if kind in ("click","fill","select","check","uncheck","hover"):
                last_action = step.order
                last_selector = sel
            if kind == "wait" and not sel:
                issue("fixed_wait", cid, "Fixed sleep supplies no behavioral evidence.", step.order)
            if kind in ("click","fill","select","assert_visible","hover","check","uncheck") and not sel:
                issue("missing_selector", cid, "Action requires a locator.", step.order, "error")
            if kind in ("assert_text","assert_url") and step.value and step.value != step.assertion:
                issue("ambiguous_assertion", cid, "Assertion has conflicting value and assertion operands. Keep the literal or regex in assertion only.", step.order, "block")
            if kind in ("assert_text","assert_url") and not (step.assertion or "").strip():
                issue("empty_assertion", cid, "Expected value is empty.", step.order, "error")
            elif kind.startswith("assert_"):
                generic = ((kind == "assert_url" and (step.assertion or "").strip() in ("/",".*",".+"))
                           or (kind == "assert_visible" and (sel in ("","body","html","#root") or sel == last_selector)))
                if generic:
                    issue("generic_assertion", cid, "Only checks the document shell or a generic URL.", step.order)
                else:
                    assertions.append(step.order)
                    if kind == "assert_url":
                        expected = step.assertion
                        if expected.startswith("/") and routes and not any(
                                route_match(r, urlsplit(expected).path) for r in routes):
                            issue("unverified_outcome", cid, f"Expected path {expected} lacks route evidence.", step.order)
                        elif current and expected == current and not last_action:
                            issue("setup_assertion", cid, "Checking the initial URL only confirms navigation.", step.order)
                            assertions.pop()
                    elif evidence and kind == "assert_visible" and evidence.get("visible", True):
                        supported.append(step.order)
                    elif kind == "assert_text":
                        texts = [evidence.get("text") or ""] if evidence else []
                        if any(step.assertion in text for text in texts):
                            supported.append(step.order)
                        else:
                            issue("unverified_outcome", cid, "Expected text requires runtime verification.", step.order)
            if kind == "click":
                href = (evidence or {}).get("href")
                edge = (current, sel, href)
                if edge in observed_edges:
                    transitions.append({"order":step.order, "from":current, "to":href, "selector":sel})
                current = urlsplit(urljoin(target or "", href)).path if href else None
        sig = tuple(signatures)
        if sig in seen:
            issue("duplicate", cid, "Another case has identical executable actions and expectations.")
        seen.add(sig)
        if len(steps) > 30:
            issue("length", cid, "Review this long scenario for independent objectives.")
        if last_action and not any(order > last_action for order in assertions):
            trailing_sleep = steps[-1].action_type == "wait" and not steps[-1].selector
            issue("unchecked_action", cid, "Final interaction has no subsequent outcome assertion.",
                  last_action, "block" if trailing_sleep else "warning")
        if not assertions and (all(s.action_type == "wait" for s in steps) or
                any(s.action_type == "wait" and not s.selector for s in steps)):
            issue("placeholder_case", cid, "Replace the placeholder with an observable outcome or defer this requirement.", severity="block")
        if tc and re.search(r"not testable|cannot (?:be )?(?:test|verify)|unavailable", tc.expected_result, re.I) and not assertions:
            issue("deferred_objective", cid, "Unavailable objective was added to the executable suite.", severity="block")
        if tc and tc.execution_metadata.get("requires_auth") and not tc.preconditions:
            issue("missing_precondition", cid, "Case assumes an authenticated fixture without stating a precondition.")
        if tc and tc.test_type in ("API", "database", "security"):
            issue("unsupported_verification", cid, "Browser actions alone cannot certify the claimed test category.")
        if not assertions:
            issue("no_assertion", cid, "No feature-specific assertion.")
        if tc and not tc.expected_result.strip():
            issue("missing_outcome", cid, "Case has no declared expected outcome.")
        linked = []
        for f in features:
            fid = f.get("feature_id") or f.get("name")
            if fid.startswith("control:"):
                matches = any((a["route"], selector_key(a["selector"])) in used_controls for a in f.get("actions", []))
            else:
                matches = any(route_match(p,r) for p in f.get("related_routes", []) for r in touched)
            if matches:
                linked.append(fid)
        objective_words = words((tc.name+" "+tc.description) if tc else "")
        trace = [c for c in clauses if len((words(c) & objective_words) - {"test","the","and","verify","a","to","for","in","of","on"}) >= 2]
        if tc:
            deps = tc.execution_metadata.get("depends_on", [])
            if deps and (not isinstance(deps,list) or any(not isinstance(d,str) or d not in declared or d == cid for d in deps)):
                issue("invalid_dependency", cid, "Case dependency references an unknown or identical case.", severity="error")
            elif deps:
                issue("cross_case_dependency", cid, "Isolated scenarios cannot rely on another case to establish state.", severity="block")
        cases.append(dict(id=cid, transitions=transitions, requirement_candidates=trace, assertions=assertions, supported_assertions=supported, features=linked,
                          routes=sorted(touched), navigation_only=all(s.action_type=="navigate" for s in steps),
                          wait_only=all(s.action_type=="wait" for s in steps)))
    for cid in declared.keys() - groups.keys():
        issue("empty_case", cid, "Declared case has no executable steps.")
    if not any(c["assertions"] for c in cases):
        issue("unmeasured_plan", None, "No case verifies a feature-specific outcome.", severity="block")
    counts = Counter(i["code"] for i in issues)
    if counts["fixed_wait"] > 1:
        issue("repeated_fixed_waits", None, "Replace repeated unconditional waits with an observable condition.", severity="block")
    return {"status": "invalid" if any(i["severity"] in ("error","block") for i in issues) else
            ("valid_with_warnings" if issues else "valid"), "issues": issues, "cases": cases,
            "metrics": {"cases": len(declared), "cases_with_assertions": sum(bool(c["assertions"]) for c in cases),
                        "navigation_only": sum(c["navigation_only"] for c in cases),
                        "wait_only": sum(c["wait_only"] for c in cases), "fixed_waits": counts["fixed_wait"],
                        "duplicate_cases": counts["duplicate"], "selectors_checked": totals["selectors"],
                        "selectors_grounded_on_route": totals["grounded_selectors"] if locators else None,
                        "unverified_selectors": counts["unverified_selector"] if locators else None,
                        "unsupported_expected_outcomes": counts["unverified_outcome"],
                        "unknown_routes": counts["unknown_route"] if routes else None,
                        "features_with_planned_assertions": len({f for c in cases if c["assertions"] for f in c["features"]}) if features else None,
                        "inventoried_features": len(features) or None, "requirement_coverage": None,
                        "duplicate_ratio": counts["duplicate"]/len(cases) if cases else None,
                        "assertion_case_ratio": sum(bool(c["assertions"]) for c in cases)/len(declared) if declared else None,
                        "evidence_backed_assertions": sum(len(c["supported_assertions"]) for c in cases),
                        "observed_navigation_edges": len(observed_edges) if features else None,
                        "planned_observed_edges": len({(w["from"],w["selector"],w["to"]) for c in cases for w in c["transitions"]}) if features else None,
                        "api_coverage": None, "security_coverage": None}}


def execution_metrics(steps, results, quality):
    orders = {step.order: step.action_type for step in steps}
    assertion_orders = {order for case in quality.get("cases", []) for order in case["assertions"]}
    counts = Counter(functional_assertions_passed=0, functional_assertions_failed=0,
                     navigation_passed=0, setup_passed=0, steps_skipped=0, execution_errors=0)
    for row in results:
        kind = orders.get(row.order)
        state = row.status.value
        if row.order in assertion_orders:
            counts["functional_assertions_" + state] += 1
        elif kind == "navigate" and state == "passed":
            counts["navigation_passed"] += 1
        elif state == "passed":
            counts["setup_passed"] += 1
        elif state == "failed":
            counts["execution_errors"] += 1
        if state == "skipped":
            counts["steps_skipped"] += 1
    outcome = {row.order: row.status.value for row in results}
    counts["planned_steps"] = len(steps)
    counts["attempted_steps"] = sum(s in ("passed","failed","healed") for s in outcome.values())
    counts["cases_with_a_passing_assertion"] = sum(any(outcome.get(i) == "passed" for i in case["assertions"])
                                                  for case in quality.get("cases", []))
    return dict(counts)

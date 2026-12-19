"""Evidence-bound browser operations and deterministic review of autonomous proposals."""
import re
import json
from collections import Counter, defaultdict
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, ValidationError

Level = Literal["low", "medium", "high"]
Category = Literal["functional", "negative", "edge", "workflow", "authentication", "authorization", "api", "security", "performance"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Case(StrictModel):
    id: str
    objective: str
    feature: str
    category: Category
    priority: Level
    risk: Level
    confidence: float
    preconditions: list[str]
    steps: list[str]
    expected: str
    dependencies: list[str]
    manual_review: bool


class Strategy(StrictModel):
    cases: list[Case]
    gaps: list[str]


def public_text(value):
    text = str(value or "").strip()
    if not text or len(text) > 120 or re.search(r"(?i)\b(?:bearer\s+|(?:password|secret|token|api[_ -]?key)\s*[:=]\s*\S+)|@|://|[?&]\w+=|[A-Za-z0-9_=-]{32,}|[\x00-\x1f]", text):
        return ""
    return text


def path_ok(path):
    return isinstance(path, str) and re.fullmatch(r"/(?:[\w./-]*)", path) and not any(
        s in (".", "..") for s in path.split("/")) and "//" not in path and not re.search(
        r"(?:^|/)(?:logout|signout|delete|remove|destroy|confirm|unsubscribe|activate|reset)(?:/|$)", path, re.I)


def build_evidence(report):
    """Keep public UI labels, route contracts and schema names. Omit field values and response bodies."""
    pages = report.get("pages_and_routes", {}).get("combined", [])
    routes = {r["route"] for r in pages if path_ok(r.get("route")) and r.get("accessibility_status") == "explored"
              and not r.get("auth_restricted") and r.get("final_route") in (None, r["route"]) and r.get("http_status") == 200}
    ops = {}
    features = {}
    fields = {}
    for f in report.get("features_and_functionality", {}).get("features", [])[:70]:
        if public_text(f.get("name")):
            features[f["name"]] = [r for r in f.get("related_routes", []) if public_text(r)]
    pages = [p for p in pages if public_text(p.get("route"))][:40]
    def add(kind, route, label, **kwargs):
        ops[f"E{len(ops)+1}"] = dict(kind=kind, route=route, label=label, **kwargs)

    for p in pages:
        route = p["route"]
        if route not in routes:
            continue
        add("navigate", route, f"Open {route}")
        for heading in dict.fromkeys(p.get("headings") or []):
            if public_text(heading) and len(heading) >= 3 and p["headings"].count(heading) == 1:
                add("heading", route, f"Heading visible: {heading}", text=heading)
                break
        elements = [e for e in report.get("ui_element_inventory", {}).get("live_elements", []) if e.get("page_route") == route
                    and e.get("visible") and e.get("primary_match_count") == 1 and e.get("global_match_count", 1) == 1
                    and public_text(e.get("primary_selector")) and not re.search(r"\[\s*value\s*=", e["primary_selector"], re.I)
                    and public_text(e.get("accessible_name"))]
        fields[route] = [dict(name=e["accessible_name"], type=public_text(e.get("input_type")) or e["tag"],
                              required=bool((e.get("constraints") or {}).get("required")))
                         for e in elements if e.get("tag") in ("input", "textarea", "select")][:6]
        for el in [e for e in elements if e.get("input_type") == "email"][:1]:
            add("email_constraint", route, f'Native email field rejects malformed text: {el["accessible_name"]}',
                selector=el["primary_selector"], source=el["element_id"])
        for el in [e for e in elements if e.get("tag") in ("select", "input", "button")][:2]:
            add("visible", route, f'Control visible: {el["accessible_name"]}', selector=el["primary_selector"], source=el["element_id"])
        for el in [e for e in elements if e.get("tag") == "a" and e.get("href") in routes and e["href"] != route][:2]:
            add("link", route, f'Follow link to {el["href"]}', selector=el["primary_selector"], dest=el["href"], source=el["element_id"])
        for api in p.get("api_calls", []):
            path = api.get("pathname")
            if api.get("method") == "GET" and path_ok(path) and api.get("status") == 200 and not re.search("auth|token|session", path, re.I):
                add("response", route, f"Observed GET {path} returns 200", path=path)
                break
    structure = report.get("project_structure") or {}
    auth = report.get("analysis_limitations") or {}
    return dict(operations=ops, features=features, fields=fields,
                auth_detected=bool(report.get("features_and_functionality", {}).get("auth_detected")),
                components=[dict(name=public_text(c.get("name")), role=public_text(c.get("role")),
                                 has_form=bool(c.get("has_form"))) for c in report.get("components", [])[:20]],
                confidence={f["name"]: f.get("confidence") for f in report.get("features_and_functionality", {}).get("features", [])
                            if f.get("name") in features},
                limitations=dict(has_source=bool(report.get("overview", {}).get("zip_filename")), has_live=bool(routes),
                                 excluded_routes=sum(p["route"] not in routes for p in pages)),
                frameworks=report.get("overview", {}).get("framework_summary"), languages=list(structure.get("languages") or []),
                pages=[dict(route=p["route"], status=p.get("accessibility_status"), component=public_text(p.get("component")),
                            forms=len(p.get("forms") or [])) for p in pages],
                models=[dict(name=public_text(m.get("name")), relationships=[public_text((x.get("target_model") or x.get("name")) if isinstance(x, dict) else x)
                           for x in (m.get("relationships") or [])[:6]]) for m in report.get("database", {}).get("models", [])[:20]],
                apis=[f"{a.get('method')} {a.get('path')}" for a in report.get("api_inventory", {}).get("endpoints", [])
                      if public_text(a.get("path"))][:45], restricted=[r for r in auth.get("auth_restricted_routes", []) if public_text(r)])


def validate_cases(cases, evidence):
    ids = Counter(c.get("id") for c in cases if isinstance(c, dict) and isinstance(c.get("id"), str))
    sequences = set()
    results = []
    for raw in cases:
        errors, review = [], []
        try:
            c = Case.model_validate(raw)
        except ValidationError as exc:
            results.append(dict(status="INVALID", reasons=[".".join(map(str, e["loc"])) + ": " + e["type"] for e in exc.errors()]))
            continue
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", c.id) or ids[c.id] != 1:
            errors.append("Give each case a unique short identifier.")
        if not 0 <= c.confidence <= 1 or not c.objective.strip() or len(c.objective) > 240 or not c.expected.strip():
            errors.append("Provide a short objective, expected outcome and confidence between 0 and 1.")
        if c.feature not in evidence["features"]:
            errors.append("Choose a feature listed in the intelligence report.")
        if c.manual_review or c.category in ("security", "performance", "authorization"):
            review.append("Requires specialist review. The functional runner cannot establish this claim.")
        if c.id in c.dependencies or any(dep not in ids for dep in c.dependencies):
            errors.append("A dependency is missing or refers to the case itself.")
        if len(c.steps) > 20:
            errors.append("Split scenarios longer than 20 browser operations.")
        if len(c.steps) != len(set(c.steps)):
            errors.append("Repeated identical operations add no new evidence.")
        if c.dependencies or c.preconditions:
            review.append("Supply independently verified setup evidence or remove the dependency.")
        ops = evidence["operations"]
        current, visited = None, set()
        for i, ref in enumerate(c.steps):
            op = ops.get(ref)
            if not op:
                errors.append(f"Unknown operation {ref[:60]}. Select an operation from the evidence list.")
                continue
            kind, route = op["kind"], op["route"]
            if kind == "navigate":
                if i:
                    errors.append("Start a separate case for a second direct navigation.")
                current = route
            elif route != current:
                errors.append(f"{ref} requires the browser to be on {route}.")
            elif kind == "link":
                current = op["dest"]
            visited.add(current)
        if c.steps:
            last = ops.get(c.steps[-1], {})
            if last.get("kind") not in ("heading", "visible", "response", "email_constraint"):
                errors.append("Finish with a supported observable assertion.")
            elif c.expected != last["label"]:
                review.append("Expected outcome exceeds the final observation. Use its exact label or provide further evidence.")
            if c.feature in evidence["features"] and not visited.intersection(evidence["features"][c.feature]):
                review.append("The executed routes do not cover this feature.")
            signature = tuple(c.steps)
            if signature in sequences and not review:
                errors.append("Duplicate operation sequence. Select one case or change its coverage.")
            elif not errors and not review:
                sequences.add(signature)
        else:
            review.append("No executable evidence yet. Add observed steps and a final assertion.")
        if c.category == "api" and not any(ops.get(x, {}).get("kind") == "response" for x in c.steps):
            review.append("This API case needs an observed response assertion.")
        if c.category == "workflow" and not any(ops.get(x, {}).get("kind") == "link" for x in c.steps):
            review.append("A navigation workflow needs an evidenced transition between pages.")
        if c.category in ("authentication", "negative", "edge") and not (
                c.category in ("negative", "edge") and c.steps and ops.get(c.steps[-1], {}).get("kind") == "email_constraint"):
            review.append("A visible control alone cannot establish this business outcome. Review the scenario.")
        status = "INVALID" if errors else "NEEDS_REVIEW" if review else "VALID"
        result = dict(status=status, reasons=errors + review)
        if status == "VALID" and c.confidence < 0.7:
            result["note"] = "Low model confidence. The exact expected observation has direct live evidence."
        results.append(result)
    return results


def compile_steps(case, evidence, target):
    origin = urlsplit(target)
    for ref in case["steps"]:
        op = evidence["operations"][ref]
        kind = op["kind"]
        action = {"navigate":"navigate", "link":"click", "visible":"assert_visible", "heading":"assert_heading", "response":"assert_response", "email_constraint":"assert_email_constraint"}[kind]
        yield dict(title=op["label"], action_type=action, selector=op.get("selector"),
                   value=f"{origin.scheme}://{origin.netloc}{op['route']}" if kind == "navigate" else None,
                   assertion=op.get("text") or op.get("path"), description=ref)


def planner_context(evidence):
    """Send a bounded cross-section, preserving full local evidence for review."""
    context = {k: v for k, v in evidence.items() if k != "operations"}
    context["operations"] = {}
    for key in ("features", "pages", "apis", "models", "restricted", "confidence", "fields"):
        value = context[key]
        context[key] = dict(list(value.items())[:30]) if isinstance(value, dict) else value[:30]
    context["fields"] = {r: fields[:3] for r, fields in list(context["fields"].items())[:10]}
    context["features"] = {name: routes[:4] for name, routes in context["features"].items()}
    # Reserve room for runnable evidence on large projects.
    for key in ("components", "fields", "models", "apis", "pages", "confidence", "features", "restricted"):
        while len(json.dumps(context)) > 6500 and len(context[key]) > 2:
            if isinstance(context[key], dict):
                context[key].popitem()
            else:
                context[key].pop()
    # Sample each route before allocating more space to heavily instrumented pages.
    groups = defaultdict(list)
    for ref, op in evidence["operations"].items():
        groups[op["route"]].append((ref, op))
    for group in groups.values():
        group.sort(key=lambda item: ["navigate", "heading", "email_constraint", "response", "link", "visible"].index(item[1]["kind"]))
    for i in range(max(map(len, groups.values()), default=0)):
        for group in groups.values():
            if i >= len(group):
                continue
            ref, op = group[i]
            item = [op["route"], op["label"]]
            if op.get("selector"):
                item.append(op["selector"])
            context["operations"][ref] = item
            if len(json.dumps(context, ensure_ascii=False)) > 12500:
                del context["operations"][ref]
                return context
    return context

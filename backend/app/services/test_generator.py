"""
Playwright test code generator using Jinja2 templates.
"""
import re
from pathlib import Path
from typing import Dict, List, Optional, Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
import structlog

from app.config import settings

log = structlog.get_logger()

# Jinja2 environment
_TEMPLATES_DIR = Path(__file__).parent.parent / "templates"
_env = Environment(
    loader=FileSystemLoader(str(_TEMPLATES_DIR)),
    autoescape=select_autoescape([]),  # JS — no HTML escaping
    trim_blocks=True,
    lstrip_blocks=True,
)


def extract_step_scenario_mapping(meta: Optional[Dict[str, Any]]) -> Dict[int, Dict[str, str]]:
    """
    Build {step_order: {"id": test_case_id, "name": test_case_name}} from plan metadata.
    Supports both explicit `step_scenarios` and legacy `test_cases[].steps` lists.
    """
    if not meta or not isinstance(meta, dict):
        return {}

    tc_names: Dict[str, str] = {}
    for tc in meta.get("test_cases") or []:
        if isinstance(tc, dict) and tc.get("id"):
            tc_names[str(tc["id"])] = str(tc.get("name") or tc["id"])

    mapping: Dict[int, Dict[str, str]] = {}
    explicit = meta.get("step_scenarios")
    if isinstance(explicit, dict):
        for order_key, tc_id in explicit.items():
            try:
                order_num = int(order_key)
            except (TypeError, ValueError):
                continue
            if tc_id:
                tc_str = str(tc_id)
                mapping[order_num] = {"id": tc_str, "name": tc_names.get(tc_str, tc_str)}

    # Fallback reconstruction from test_cases[].steps for existing saved plans
    for tc in meta.get("test_cases") or []:
        if not isinstance(tc, dict) or not tc.get("id"):
            continue
        tc_id = str(tc["id"])
        tc_name = str(tc.get("name") or tc_id)
        for item in tc.get("steps") or []:
            m = re.match(r"^\s*(\d+)\s*$", str(item))
            if m:
                order_num = int(m.group(1))
                if order_num not in mapping:
                    mapping[order_num] = {"id": tc_id, "name": tc_name}

    return mapping


def group_steps_by_scenario(
    plan_name: str,
    steps: List[dict],
    default_start_url: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Group steps by `test_case_id` when multiple distinct scenarios exist so each
    scenario runs in an isolated Playwright `test(...)` block while dependent steps
    inside the same scenario still share page state.
    Single-scenario or untagged step lists produce one unified `test(...)` block.
    """
    if not steps:
        return [{"id": "SCENARIO-1", "test_title": plan_name, "steps": [], "bootstrap_url": None}]

    distinct_ids = []
    for step in steps:
        tc_id = step.get("test_case_id")
        if tc_id and tc_id not in distinct_ids:
            distinct_ids.append(tc_id)

    if len(distinct_ids) <= 1:
        bootstrap = default_start_url if steps[0].get("action_type") != "navigate" else None
        return [{"id": distinct_ids[0] if distinct_ids else "SCENARIO-1", "test_title": plan_name, "steps": steps, "bootstrap_url": bootstrap}]

    # Infer fallback start URL if any independent scenario begins without `navigate`
    fallback_url = default_start_url
    if not fallback_url:
        for step in steps:
            if step.get("action_type") == "navigate" and step.get("value"):
                fallback_url = step["value"]
                break

    groups = {}
    tc_id = "SCENARIO-1"
    for step in steps:
        tc_id = str(step.get("test_case_id") or tc_id)
        if tc_id not in groups:
            label = step.get("test_case_name") or step.get("title") or "Scenario"
            groups[tc_id] = {"id": tc_id, "test_title": f"{tc_id}: {label}", "steps": [], "bootstrap_url": None}
        groups[tc_id]["steps"].append(step)

    scenarios = list(groups.values())
    for grp in scenarios:
        first_step = grp["steps"][0]
        if first_step.get("action_type") != "navigate" and fallback_url:
            grp["bootstrap_url"] = fallback_url

    return scenarios


def generate_playwright_test(
    plan_name: str,
    steps: List[dict],
    total_timeout_ms: int = 120_000,
    default_start_url: Optional[str] = None,
    approved_routes: Optional[List[str]] = None,
    step_routes: Optional[Dict[str, str]] = None,
) -> str:
    """
    Render a Playwright test file from a list of step dicts.

    Each step dict must have at minimum:
        order, title, action_type
    Optional: description, selector, value, assertion, timeout_ms, retry_count,
              is_sensitive, test_case_id, test_case_name
    """
    scenarios = group_steps_by_scenario(plan_name, steps, default_start_url=default_start_url)
    for scenario in scenarios:
        navigation = None
        fields = {}
        previous = None
        prepared = []
        for step in scenario["steps"]:
            action = step["action_type"]
            selector = step.get("selector")
            needs = set()
            if action == "navigate":
                navigation = step["order"]
                fields.clear()
            elif action != "screenshot":
                if navigation is not None:
                    needs.add(navigation)
                if action == "click":
                    needs.update(fields.values())
                    fields.clear()
                    if previous and previous["action_type"] == "click":
                        needs.add(previous["order"])
                elif action in ("fill", "select", "check", "uncheck"):
                    fields[selector] = step["order"]
                elif action.startswith("assert_") or action == "wait":
                    if selector in fields:
                        needs.add(fields[selector])
                    if previous and previous["action_type"] in ("click", "fill", "select", "check", "uncheck"):
                        needs.add(previous["order"])
            limit = settings.PLAYWRIGHT_NAVIGATION_TIMEOUT_MS if action == "navigate" else settings.PLAYWRIGHT_ACTION_TIMEOUT_MS
            timeout = min(max(1, int(step.get("timeout_ms") or limit)), limit)
            prepared.append({**step, "timeout_ms": timeout, "prerequisites": sorted(needs)})
            previous = step
        scenario["steps"] = prepared
    template = _env.get_template("playwright_test.js.j2")
    return template.render(
        plan_name=plan_name,
        steps=steps,
        scenarios=scenarios,
        approved_routes=approved_routes,
        target_url=default_start_url,
        step_routes=step_routes or {},
        navigation_timeout=settings.PLAYWRIGHT_NAVIGATION_TIMEOUT_MS,
        total_timeout_ms=total_timeout_ms,
    )

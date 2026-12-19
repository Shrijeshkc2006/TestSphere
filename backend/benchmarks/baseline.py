"""Measure production context selection and generated browser checks on local fixtures."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from app.services.project_intelligence_context import select_relevant_project_intelligence

FIXTURES = Path(__file__).with_name("apps.json")
BUDGET = 512
SPLITS = ("dev", "validation", "test")


def load_apps():
    apps = json.loads(FIXTURES.read_text(encoding="utf-8"))
    if len({app["id"] for app in apps}) != len(apps):
        raise ValueError("Each app must belong to a single split")
    for app in apps:
        flow = app["workflow"]
        if app["split"] not in SPLITS or flow["button"] not in app["buttons"]:
            raise ValueError(f"Invalid split or workflow for {app['id']}")
        if not app["queries"] or any(not q or key not in app["buttons"] for q, key in app["queries"]):
            raise ValueError(f"Missing query or target for {app['id']}")
    return apps


def inventory(app):
    route = "/" + app["id"]
    elements = [
        dict(page_route=route, tag="button", role="button", accessible_name=name,
             primary_selector="#" + key, primary_match_count=1, confidence=0.95)
        for key, name in app["buttons"].items()
    ]
    return {
        "pages_and_routes": {"combined": [{"route": route, "accessibility_status": "explored"}]},
        "ui_element_inventory": {"live_elements": elements},
    }


def retrieval(apps, select=select_relevant_project_intelligence):
    rows = []
    for app in apps:
        data = inventory(app)
        for query, key in app["queries"]:
            # Only observed evidence and the request go to the ranker.
            result = select(data, query, token_budget=BUDGET)["selection_summary"]
            ranked = result["preserved_high_confidence_selectors"]
            target = "#" + key
            rows.append(dict(app=app["id"], query=query, target=target, top3=ranked[:3],
                             rank=ranked.index(target) + 1 if target in ranked else None,
                             estimated_tokens=result["project_intelligence_tokens"]))
    return {
        "queries": len(rows),
        "hits_at_1": sum(r["rank"] == 1 for r in rows),
        "hits_at_3": sum(r["rank"] in (1, 2, 3) for r in rows),
        "mean_reciprocal_rank": round(sum(1 / r["rank"] for r in rows if r["rank"]) / len(rows), 4),
        "rows": rows,
    }


def evaluate(split, browser=False):
    apps = [app for app in load_apps() if app["split"] == split]
    report = {
        "version": 1, "split": split, "selector_token_budget": BUDGET,
        "fixtures_sha256": hashlib.sha256(FIXTURES.read_text(encoding="utf-8").encode()).hexdigest(),
        "retrieval": retrieval(apps),
    }
    if browser:
        from .browser import run_browser
        rows = run_browser(apps)
        report["browser"] = {"counts": dict(Counter(r["outcome"] for r in rows)), "rows": rows}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=SPLITS, default="dev")
    parser.add_argument("--browser", action="store_true", help="Also run local generated Playwright checks")
    parser.add_argument("--output", type=Path, help="Write a JSON report including individual predictions")
    args = parser.parse_args()
    report = evaluate(args.split, args.browser)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    else:
        print(json.dumps(report, indent=2))
    metrics = report["retrieval"]
    print(f"{args.split}: {metrics['queries']} queries, {metrics['hits_at_1']} first, "
          f"{metrics['hits_at_3']} top three, MRR {metrics['mean_reciprocal_rank']}")
    if args.browser:
        print(report["browser"]["counts"])


if __name__ == "__main__":
    main()

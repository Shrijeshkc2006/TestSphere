import json

import pytest

from benchmarks.baseline import FIXTURES, SPLITS, evaluate, load_apps, retrieval
from benchmarks.browser import VARIANTS, classify, scenarios


def test_baseline_splits_and_labels():
    apps = load_apps()
    assert {app["split"] for app in apps} == set(SPLITS)
    for app in apps:
        assert app["workflow"]["expected"] not in app["workflow"]["wrong"]
        assert len(app["buttons"]) > 3
        assert len(set(q for q, _ in app["queries"])) == len(app["queries"])
    for split in ("dev", "validation"):
        saved = json.loads((FIXTURES.parent / f"{split}.json").read_text(encoding="utf-8"))
        current = evaluate(split)
        assert saved["fixtures_sha256"] == current["fixtures_sha256"]
        assert saved["split"] == split
        assert saved["retrieval"]["queries"] == current["retrieval"]["queries"]
        assert {r["app"] for r in current["retrieval"]["rows"]} == {
            app["id"] for app in apps if app["split"] == split
        }
        assert len(saved["browser"]["rows"]) == len(VARIANTS) * sum(a["split"] == split for a in apps)


def test_retrieval_scores_missing_targets_as_zero_and_keeps_labels_out():
    app = dict(id="tiny", buttons={"a": "First", "b": "Second", "c": "Third"},
               queries=[("one", "a"), ("two", "b"), ("three", "c")])

    def rank(data, query, token_budget):
        assert set(data) == {"pages_and_routes", "ui_element_inventory"}
        assert data["pages_and_routes"]["combined"][0]["route"] == "/tiny"
        return {"selection_summary": {
            "preserved_high_confidence_selectors": ["#a", "#b"],
            "project_intelligence_tokens": 30,
        }}

    result = retrieval([app], rank)
    assert [r["rank"] for r in result["rows"]] == [1, 2, None]
    assert (result["hits_at_1"], result["hits_at_3"]) == (1, 2)
    assert result["mean_reciprocal_rank"] == 0.5


def test_browser_cases_keep_original_action_and_assertion():
    app = load_apps()[0]
    steps, cases = scenarios([app])
    assert len(cases) == len(VARIANTS)
    assert [s["order"] for s in steps] == list(range(1, len(steps) + 1))
    for _, _, start in cases:
        nav, click, check = steps[start - 1:start + 2]
        assert nav["value"].startswith("data:text/html")
        assert click["selector"] == "#" + app["workflow"]["button"]
        assert check["assertion"] == app["workflow"]["expected"]


def test_avoid_crediting_false_passes_or_runner_errors():
    passed = ["passed"] * 3
    for variant in ("wrong", "negated", "removed"):
        assert classify(variant, passed) == "false_pass"
    assert classify("negated", ["passed", "passed", "failed"]) == "defect_detected"
    assert classify("renamed", ["passed", "failed", "skipped"]) == "locator_break"
    assert classify("removed", ["passed", "failed", "skipped"]) == "missing_control_detected"
    with pytest.raises(RuntimeError):
        classify("wrong", ["failed", "skipped", "skipped"])
    with pytest.raises(RuntimeError):
        classify("wrong", ["passed", "failed", "skipped"])

"""Autonomous planning contract, execution isolation and public project inputs."""
import copy
import json

import pytest

from app.services.autonomous_validation import build_evidence, validate_cases
from app.services.strategy_report import summarize_strategy
from tests.test_project_analysis_phase1 import (
    _make_zip, _sample_fullstack_files, phase1_db, phase1_client, owner_user, other_user,
)


def sample():
    page = dict(route="/docs", final_route="/docs", accessibility_status="explored", http_status=200,
                headings=["Documentation"], forms=[], api_calls=[])
    feature = dict(name="Docs", related_routes=["/docs"])
    report = {"pages_and_routes": {"combined": [page]}, "features_and_functionality": {"features": [feature]}}
    evidence = build_evidence(report)
    case = dict(id="T1", objective="See the documentation heading", feature="Docs", category="functional",
                risk="low", priority="medium", confidence=0.9, preconditions=[], dependencies=[],
                steps=["E1", "E2"], expected="Heading visible: Documentation", manual_review=False)
    return evidence, case


@pytest.mark.parametrize("change,status", [
    ({}, "VALID"), ({"expected": "User can publish a document"}, "NEEDS_REVIEW"),
    ({"steps": ["E1", "missing"]}, "INVALID"), ({"steps": ["E2"]}, "INVALID"),
    ({"steps": ["E1"]}, "INVALID"), ({"steps": []}, "NEEDS_REVIEW"),
    ({"feature": "Missing"}, "INVALID"), ({"category": "security"}, "NEEDS_REVIEW"),
    ({"preconditions": ["Logged in"]}, "NEEDS_REVIEW"), ({"confidence": 1.1}, "INVALID"),
    ({"confidence": "0.9"}, "INVALID"), ({"manual_review": True}, "NEEDS_REVIEW"),
    ({"dependencies": ["T1"]}, "INVALID"), ({"category": "api"}, "NEEDS_REVIEW"),
])
def test_local_decisions(change, status):
    e, c = sample()
    result, = validate_cases([{**c, **change}], e)
    assert result["status"] == status
    assert bool(result["reasons"]) == (status != "VALID")


def test_duplicates_and_incomplete_cases_stay_visible():
    e, c = sample()
    assert [v["status"] for v in validate_cases([c, c], e)] == ["INVALID", "INVALID"]
    assert [v["status"] for v in validate_cases([c, {**c, "id": "T2"}, {}], e)] == ["VALID", "INVALID", "INVALID"]


def test_private_and_ambiguous_observations_are_excluded():
    page = dict(route="/", final_route="/", accessibility_status="explored", http_status=200,
                headings=["user@example.com", "API key: sample"], api_calls=[])
    el = dict(tag="button", primary_match_count=2, visible=True, accessible_name="Save", page_route="/", primary_selector="button")
    evidence = build_evidence({"pages_and_routes":{"combined":[page, {**page, "route":"/private", "auth_restricted":True}]},
                               "ui_element_inventory":{"live_elements":[el]}})
    assert list(evidence["operations"].values()) == [dict(kind="navigate",route="/",label="Open /")]


def test_failed_and_unexecuted_cases_remain_distinct():
    e,c = sample()
    records = [
        dict(case=c, validation=validate_cases([c], e)[0], decision="approved"),
        dict(case={**c,"id":"T2"}, validation={"status":"NEEDS_REVIEW","reasons":["needs evidence"]}, decision="rejected"),
    ]
    strategy = dict(id="s", analysis_id="a", cases=records, gaps=["Private account setup"])
    event = dict(order=1,title="Read heading",status="failed",error_message="strict mode violation")
    report = summarize_strategy(strategy, {"1":"T1"}, [event], ["screenshots/failure.png"])
    assert report["outcomes"] == dict(passed=0, failed=1, skipped=0, untested=1)
    assert report["cases"][0]["diagnosis"]["verified_fix"] is False
    assert report["cases"][1]["failures"] == []


@pytest.mark.asyncio
async def test_single_input_planning_approval_and_replay(phase1_client, owner_user, other_user, monkeypatch, tmp_path):
    headers = {"Authorization":"Bearer "+owner_user[1]}
    other = {"Authorization":"Bearer "+other_user[1]}
    async def live(**kwargs):
        return dict(reachable=True, pages=[dict(requested_route="/docs", final_route="/docs", headings=["Documentation"],
                                                http_status=200, accessibility_status="explored", elements=[])])
    monkeypatch.setattr("app.services.project_analyzer.explore_live_app", live)
    async def reports(**kwargs):
        return {}
    monkeypatch.setattr("app.api.project_analysis.generate_and_save_analysis_reports", reports)
    async def create(body):
        response = await phase1_client.post("/api/projects/analyze-and-create",headers=headers,json=body)
        assert response.status_code == 200, response.text
        return response.json()["project"]["id"]
    archive = _make_zip(tmp_path / "sample.zip", _sample_fullstack_files("Example/"))
    upload = await phase1_client.post("/api/uploads",headers=headers,files={"file":("sample.zip",archive.read_bytes(),"application/zip")})
    zip_project = await create(dict(name="Source only",upload_id=upload.json()["id"]))
    pid = await create(dict(name="Live only", target_url="http://localhost:5175"))
    calls = []
    async def groq(prompt, system, **args):
        context = json.loads(prompt)
        calls.append(context)
        _,c = sample()
        c["feature"] = next(iter(context["features"]), "Docs")
        c.update(start="E1" if context["operations"] else "manual", steps=["E2"] if context["operations"] else [])
        return json.dumps(dict(cases=[c, {**c,"id":"T2","expected":"Unsupported behavior"}],gaps=["Private routes"])), "openai/gpt-oss-120b"
    monkeypatch.setattr("app.api.autonomous._invoke_groq",groq)
    static = await phase1_client.post(f"/api/projects/{zip_project}/strategies",headers=headers)
    assert static.status_code == 201, static.text
    assert all(v["status"] != "VALID" for v in static.json()["validation"])
    base = f"/api/projects/{pid}/strategies"
    res = await phase1_client.post(base,headers=headers)
    assert res.status_code == 201, res.text
    proposal = res.json()
    assert [v["status"] for v in proposal["validation"]] == ["VALID","NEEDS_REVIEW"]
    url = base + "/" + proposal["id"]
    body = dict(cases=proposal["cases"], approved=[1], rejected=[])
    assert (await phase1_client.post(url+"/approve",headers=headers,json=body)).status_code == 422
    body.update(approved=[0],rejected=[1])
    assert (await phase1_client.post(url+"/approve",headers=other,json=body)).status_code == 404
    assert (await phase1_client.post(url+"/save",headers=headers,json=body)).status_code == 200
    assert (await phase1_client.get(base+"/latest",headers=headers)).json()["review"] == body
    corrupted = copy.deepcopy(body)
    corrupted["cases"][0]["steps"] = ["unknown"]
    assert (await phase1_client.post(url+"/validate",headers=headers,json=corrupted)).json()[0]["status"] == "INVALID"
    assert (await phase1_client.post(url+"/approve",headers=headers,json=corrupted)).status_code == 422
    res = await phase1_client.post(url+"/approve",headers=headers,json=body)
    assert res.status_code == 201,res.text
    plan_id = res.json()["id"]
    assert (await phase1_client.post(url+"/approve",headers=headers,json=body)).json()["id"] == plan_id
    plan_url = "/api/test-plans/"+plan_id
    plan = (await phase1_client.get(plan_url,headers=headers)).json()
    assert len(plan["steps"]) == 2 and plan["total_test_cases"] == 1
    step = plan["steps"][0]
    assert (await phase1_client.patch(plan_url+"/steps/"+step["id"],headers=headers,json=step)).status_code == 409
    assert len(calls) == 2  # one request per generated strategy, zero for validation/approval

def test_measured_outcome_independent_of_feature_discovery_score():
    evidence, case = sample()
    verdict, = validate_cases([{**case, "confidence": 0.5}], evidence)
    assert verdict["status"] == "VALID" and "direct live evidence" in verdict["note"]
    verdict, = validate_cases([{**case, "confidence": 0.5, "expected": "Account created"}], evidence)
    assert verdict["status"] == "NEEDS_REVIEW"


def test_observed_link_must_lead_to_the_assertion_route():
    evidence, case = sample()
    evidence["operations"].update(E3=dict(kind="link", route="/docs", dest="/other", label="Follow link to /other"),
                                  E4=dict(kind="heading", route="/other", label="Heading visible: Other", text="Other"))
    valid = {**case, "steps":["E1","E3","E4"], "category":"workflow", "expected":"Heading visible: Other"}
    assert validate_cases([valid],evidence)[0]["status"] == "VALID"
    assert validate_cases([{**valid,"steps":["E1","E3","E2"]}],evidence)[0]["status"] == "INVALID"

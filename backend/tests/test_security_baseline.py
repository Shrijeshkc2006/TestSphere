from datetime import datetime, timezone, timedelta
import json
import socket

import pytest
from tests.test_project_analysis_phase1 import phase1_client, phase1_db, owner_user, other_user

from app.security.engine import assess, CATEGORIES, summarize
from app.security.source import source_indicators, pinned_packages
from app.services.report_service import generate_html_report, generate_json_report


def snapshot(**overrides):
    doc = dict(origin="https://fixture.test", path="/sample", captured_at=1750000000,
               csp_script_policy=True, frame_control=True, nosniff=True, referrer=True, permissions=True, hsts=True,
               cookies=[dict(http_only=True,secure=True,same_site="lax")], tls=dict(starts=1740000000,expires=1760000000),
               mixed_content=False, cors_wildcard=False, cors_credentials=False, disclosures=[], api=[])
    return {"baseline_security_evidence":{"documents":[{**doc, **overrides}], "source":{}}}


def run(category, **changes):
    return assess(category, snapshot(**changes), "https://fixture.test")


def test_headers_graded_independently():
    good=run("headers")
    assert len(good)==6 and all(f["verification_status"]=="NOT_VULNERABLE" for f in good)
    rows=run("headers",nosniff=False,csp_script_policy=False)
    assert {f["title"] for f in rows if f["verification_status"]=="POTENTIAL"}=={"X-Content-Type-Options","Content-Security-Policy"}


def test_http_hsts_and_tls_are_untested():
    r=snapshot(origin="http://fixture.test")
    for category,title in (("headers","Strict-Transport-Security"),("tls","Certificate inspection")):
        found=next(x for x in assess(category,r,"http://fixture.test") if x["title"]==title)
        assert found["verification_status"]=="NOT_TESTED"


def test_session_flags_and_absent_cookie():
    rows=run("sessions",cookies=[dict(http_only=False,secure=False,same_site="none")])
    assert rows[0]["verification_status"]=="POTENTIAL" and "HttpOnly" in rows[0]["evidence"]
    assert run("sessions")[0]["verification_status"]=="NOT_VULNERABLE"
    assert all(f["verification_status"]=="NOT_TESTED" for f in run("sessions",cookies=[]))


def test_cors_does_not_confirm_exploitability():
    row=run("cors",cors_wildcard=True,cors_credentials=True)[0]
    assert row["verification_status"]=="NEEDS_REVIEW" and "rejected" in row["evidence"]
    assert run("cors")[0]["verification_status"]=="NOT_VULNERABLE"


def test_tls_dates_at_capture_and_mixed_content():
    rows=run("tls",tls=dict(starts=1,expires=2),mixed_content=True)
    assert sum(r["verification_status"]=="POTENTIAL" for r in rows)==2
    assert sum(r["verification_status"]=="NOT_VULNERABLE" for r in run("tls"))==2


def test_api_status_and_disclosure_are_independent():
    api=run("api",api=[dict(method="GET",path="/items",status=503),dict(method="GET",path="/public",status=200)])
    assert [r["verification_status"] for r in api]==["NEEDS_REVIEW","NOT_VULNERABLE","NOT_TESTED"]
    rows=run("disclosure",disclosures=["database error signature"])
    assert any(r["verification_status"]=="POTENTIAL" for r in rows)


@pytest.mark.parametrize("kind,synthetic_text",[
    ("sql",'cursor.execute(f"constant")'),("xss","view.innerHTML = label"),
    ("traversal","send_file(request.args.get(name))"),("disclosure","-----BEGIN PRIVATE KEY-----")
])
def test_source_candidate_is_never_an_exploit(kind,synthetic_text):
    records=source_indicators("src/sample.py",synthetic_text)
    assert records==[dict(kind=kind,file="src/sample.py",line=1)]
    report=snapshot()
    report["baseline_security_evidence"]["source"]=dict(files_reviewed=1,indicators=records)
    result=assess(kind,report,"https://fixture.test")
    assert result[0]["verification_status"]=="NEEDS_REVIEW"
    assert synthetic_text not in json.dumps(result)
    assert not source_indicators("src/sample.py","print('ordinary source')")


def test_assessment_cannot_send_probes_or_cross_scope(monkeypatch):
    def network_denied(*args,**kwargs):
        pytest.fail("The offline assessment attempted network access")
    monkeypatch.setattr(socket.socket,"connect",network_denied)
    r=snapshot(origin="https://fixture.test:9443", disclosures=["database error signature"])
    for category in CATEGORIES:
        assert all(f["verification_status"]=="NOT_TESTED" for f in assess(category,r,"https://fixture.test:443"))
    assert all(f["verification_status"]=="NOT_TESTED" for f in assess("headers",snapshot(path="//elsewhere"),"https://fixture.test"))


def test_dependency_matching_requires_fresh_local_data(tmp_path):
    packages=pinned_packages("requirements.txt","sample==1.0\nunpinned>=2\n")
    assert packages==[dict(ecosystem="PyPI",name="sample",version="1.0")]
    npm=pinned_packages("package-lock.json", json.dumps({"packages":{"node_modules/sample":{"version":"1.2.3"}}}))
    assert npm==[dict(ecosystem="npm",name="sample",version="1.2.3")]
    r={"baseline_security_evidence":{"source":{"packages":packages}}}
    file=tmp_path/"snapshot.json"
    advisory=dict(id="FIXTURE-1",affected=[{"package":{"ecosystem":"PyPI","name":"sample"},"versions":["1.0"]}])
    for age,state in ((45,"NOT_TESTED"),(0,"POTENTIAL")):
        data=dict(generated_at=(datetime.now(timezone.utc)-timedelta(days=age)).isoformat(),advisories=[advisory])
        file.write_text(json.dumps(data))
        row=assess("dependencies",r,None,str(file))[0]
        assert row["verification_status"]==state
    assert assess("dependencies",r,None)[0]["verification_status"]=="NOT_TESTED"
    r["baseline_security_evidence"]["source"]["packages"]=npm
    assert all(f["verification_status"]!="POTENTIAL" for f in assess("dependencies",r,None,str(file)))


def test_reports_and_duplicate_evidence():
    r=snapshot(nosniff=False)
    r["baseline_security_evidence"]["documents"]*=2
    summary=summarize({"headers":assess("headers",r,"https://fixture.test")})
    assert summary["checks_performed"]==6 and summary["states"]["POTENTIAL"]==1
    report=dict(id="fixture",status="completed",security_assessment=summary)
    html=generate_html_report(report)
    assert "Security Assessment" in html and "X-Content-Type-Options" in html and "nosniff" in html
    assert json.loads(generate_json_report(report))["security_assessment"]["states"]["CONFIRMED"]==0
    assert "Security Assessment" not in generate_html_report(dict(id="legacy",status="passed"))

def test_offline_source_assessment_leaves_fixture_database_unchanged(tmp_path, monkeypatch):
    import sqlite3
    import subprocess
    db=sqlite3.connect(tmp_path/"fixture.db")
    db.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, note TEXT)")
    db.execute("INSERT INTO records VALUES (1,'fixture')")
    db.commit()
    before=list(db.iterdump())
    def prohibited(*args, **kwargs):
        pytest.fail("Source review attempted execution")
    monkeypatch.setattr(subprocess,"Popen",prohibited)
    monkeypatch.setattr(sqlite3,"connect",prohibited)
    scoped=snapshot()
    scoped["baseline_security_evidence"]["source"]={
        "files_reviewed":1, "indicators":source_indicators("example.py",'cursor.execute(f"constant")\nview.innerHTML = note')}
    for category in ("sql","xss"):
        assert assess(category,scoped,"https://fixture.test")[0]["verification_status"]=="NEEDS_REVIEW"
    assert list(db.iterdump())==before
    db.close()


@pytest.mark.asyncio
async def test_run_approval_requires_owner_scope_and_approved_plan(phase1_client,phase1_db,owner_user,other_user):
    from app.models import Project, ProjectAnalysis, ProjectType, TestPlan, TestPlanStatus
    project=Project(owner_id=owner_user[0].id,name="Fixture",project_type=ProjectType.URL,target_url="https://fixture.test")
    phase1_db.add(project)
    await phase1_db.flush()
    analysis=ProjectAnalysis(project_id=project.id,target_url=project.target_url,status="completed",
                             match_status="single_source",match_confidence=0,analysis_data=snapshot())
    plan=TestPlan(project_id=project.id,name="Draft",status=TestPlanStatus.DRAFT)
    phase1_db.add_all([analysis,plan])
    await phase1_db.flush()
    body=dict(project_id=project.id,security_analysis_id=analysis.id,security_categories=["headers"])
    async def post(user,**change):
        return await phase1_client.post("/api/test-runs",headers={"Authorization":"Bearer "+user[1]},json={**body,**change})
    assert (await post(other_user)).status_code==404
    assert (await post(owner_user,security_categories=["unknown"])).status_code==422
    assert (await post(owner_user,security_categories=["headers","headers"])).status_code==422
    assert (await post(owner_user,test_plan_id=plan.id)).status_code==422
    assert (await post(owner_user,security_analysis_id="unknown")).status_code==409
    project.target_url="https://fixture.test:9443"
    await phase1_db.flush()
    assert (await post(owner_user)).status_code==409

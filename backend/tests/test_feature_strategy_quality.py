import pytest
from pydantic import ValidationError

from app.services.ai_service import AITestPlan
from app.services.feature_strategy import discover_features, build_strategy
from app.services.plan_quality import assess_plan
from app.services.project_static_analyzer import _jsx_routes, _control_contracts
from app.services.security_review import security_review


def plan_for(steps):
    return AITestPlan(name="Invoice review", steps=[
        dict(title="Review invoice", test_case_id="invoice", order=i, **step)
        for i, step in enumerate(steps, 1)
    ])


def test_route_component_control_evidence_outside_ecommerce():
    jsx = '<Route path="/work" element={<Guard><Layout /></Guard>}><Route path="invoices" element={<Invoices />} /></Route>'
    assert list(_jsx_routes(jsx))[-1] == ("/work/invoices", "Invoices", ["Guard"])
    src = """const p = new URLSearchParams(); p.set("by", sort);
    <select onChange={e => setUrl({by: e.target.value})} data-testid="invoice-sort">"""
    contract = _control_contracts(src)
    assert contract["invoice-sort"]["query_keys_in_handler"] == ["by"]
    route = {"route":"/work/invoices", "final_route":"/work/invoices", "live_explored":True,
             "accessibility_status":"explored","static_source":"App.jsx","component":"Invoices"}
    comp = {"name":"Invoices","component_id":"comp:Invoices","source_file":"Invoices.jsx","control_contracts":contract}
    element = {"page_route":route["route"],"tag":"select","data_testid":"invoice-sort","primary_match_count":1,
               "primary_selector":"#sort","source_component":"Invoices","source_component_id":"comp:Invoices",
               "element_id":"control:1","accessible_name":"Invoice sort"}
    features = discover_features([route], [comp], [element], [])
    strategy = build_strategy({"features_and_functionality":{"features":features}}, "Sort invoices by date")
    capability = next(s for s in strategy if s["feature"].startswith("control:"))
    assert capability["controls"][0]["source_event"]["events"] == ["onChange"]
    assert capability["opportunities"][0]["data"] == ["by"]


def test_quality_gate_distinguishes_setup_from_verification_and_route_scope():
    plan = plan_for([dict(action_type="navigate",value="/a"),dict(action_type="assert_url", assertion="/a"),
                     dict(action_type="assert_visible",selector="#result"),
                     dict(action_type="assert_text",selector="#result",value="Done",assertion="Contains Done")])
    report = {"ui_element_inventory":{"live_elements":[{"page_route":"/b","primary_selector":"#result"}]},
              "pages_and_routes":{"combined":[{"route":"/a"},{"route":"/b"}]}}
    q = assess_plan(plan,report,None,"http://example.test","Check results")
    assert q["status"] == "invalid"
    assert q["metrics"]["unverified_selectors"] == 2
    assert q["cases"][0]["assertions"] == [3,4]
    assert {"ambiguous_assertion","setup_assertion"} <= {i["code"] for i in q["issues"]}


def test_placeholder_and_off_target_navigation_are_flagged():
    q = assess_plan(plan_for([dict(action_type="navigate",value="https://other.test"),
                              dict(action_type="wait",value="500")]),{},None,"https://example.test","Check invoices")
    assert q["metrics"]["fixed_waits"] == 1
    assert {i["code"] for i in q["issues"]} >= {"target_scope","no_assertion","placeholder_case"}


def test_two_search_forms_on_one_page_must_keep_their_own_input_and_submit():
    plan = plan_for([dict(action_type="navigate", value="/items"), dict(action_type="fill", selector="#query", value="book"),
                     dict(action_type="click", selector="#submit"), dict(action_type="assert_text", selector="#item", assertion="Book")])
    fields = [{"page_route": "/items", "primary_selector": "#query", "form_index": 0},
              {"page_route": "/items", "primary_selector": "#submit", "form_index": 1, "submits_form": True}]
    data = {"ui_element_inventory": {"live_elements": fields}}
    def findings():
        return {i["code"] for i in assess_plan(plan, data, None, "http://example.test", "Search")["issues"]}
    assert "unrelated_form_submit" in findings()
    fields[0]["form_index"] = 1
    assert "unrelated_form_submit" not in findings()
    del fields[0]["form_index"]
    assert "unrelated_form_submit" not in findings()


def test_express_mounts_and_rate_limiters_are_distinct_from_scoped_access_guards():
    from app.services.project_static_analyzer import _express_guards_before
    source = """app.use('/api/auth/login', authLimiter); app.use('/api/auth', authRoutes);
                app.use('/api/private', requireAuth); router.use(authenticate, requireRole('ADMIN'));"""
    assert _express_guards_before(source, 'app', '/api/openapi.json') == []
    assert _express_guards_before(source, 'app', '/api/private/items') == ['requireAuth']
    assert _express_guards_before(source, 'router', '/items') == ['authenticate']


def test_only_unambiguous_local_step_numbers_are_normalized():
    def parse(ids):
        return AITestPlan(name="Sample", steps=[dict(title="Inspect",action_type="assert_visible",
            selector="#item",order=n,test_case_id=cid) for cid,n in ids])
    assert [s.order for s in parse([("a","1"),("a",2),("b",1)]).steps] == [1,2,3]
    with pytest.raises(ValidationError):
        parse([("a",1),("a",1)])


def test_only_unconditional_wait_before_same_case_assertion_is_removed():
    from app.services.plan_quality import remove_redundant_assertion_waits
    plan = plan_for([dict(action_type="navigate", value="/"), dict(action_type="wait"),
                     dict(action_type="assert_text", selector="#result", assertion="Book"),
                     dict(action_type="wait", selector="#done"), dict(action_type="assert_visible", selector="#done")])
    assert [r["original_order"] for r in remove_redundant_assertion_waits(plan)] == [2]
    assert [s.order for s in plan.steps] == [1,2,3,4]
    assert plan.steps[2].selector == "#done"
    assert remove_redundant_assertion_waits(plan) == []


def test_missing_navigation_and_trailing_sleep_cannot_verify_the_last_interaction():
    plan = plan_for([dict(action_type="navigate"), dict(action_type="assert_visible",selector="#initial"),
                     dict(action_type="fill",selector="#search",value="missing"), dict(action_type="wait")])
    findings = assess_plan(plan, {}, None, "http://example.test", "Search")["issues"]
    assert {i["code"] for i in findings if i["severity"] == "block"} == {"missing_destination", "unchecked_action"}


def test_review_records_must_match_archive_origin_and_passive_profile():
    data = {"overview":{"target_url":"https://example.test/app"},"api_inventory":{"endpoints":[]}}
    scope = {"archive_sha256":"abc","origin":"https://example.test"}
    record = dict(tool="OWASP ZAP", profile="passive",scope=scope,reference="review.json")
    assert security_review(data,"abc",[record])["confirmed_vulnerabilities"] is None
    with pytest.raises(ValueError):
        security_review(data,"other",[record])

def test_named_link_grounding_preserves_user_intent_and_records_evidence():
    from app.services.plan_quality import ground_declared_links
    raw = "a[href='/login']"
    scoped = "[data-testid='prompt'] a[href='/login']"
    features = {"features_and_functionality":{"features":[{
        "actions":[{"route":"/cart","selector":scoped,"unique":True},
                   {"route":"/cart","selector":"#nav-login","unique":True}],
        "workflows":[{"from":"/cart","to":"/login","via":scoped,"label":"Sign In","evidence":"e1"},
                     {"from":"/cart","to":"/login","via":"#nav-login","label":"Account","evidence":"e2"}]}]}}
    plan = plan_for([dict(action_type="navigate",value="/cart"), dict(action_type="click",selector=raw)])
    assert ground_declared_links(plan,features,"http://test") == []
    plan.steps[1].title = "Follow Sign In"
    assert ground_declared_links(plan,features,"http://test")[0]["evidence"] == "e1"
    assert plan.steps[1].selector == scoped

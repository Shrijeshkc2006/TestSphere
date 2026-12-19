from collections import Counter, defaultdict


def summarize_strategy(strategy, mapping, steps, screenshots):
    groups = defaultdict(list)
    for s in steps:
        groups[mapping.get(str(s["order"]))].append(s)
    validation, decisions, outcomes = Counter(), Counter(), Counter()
    for counter, keys in ((validation, ("VALID", "NEEDS_REVIEW", "INVALID")),
                          (decisions, ("approved", "rejected", "undecided")),
                          (outcomes, ("passed", "failed", "skipped", "untested"))):
        counter.update(dict.fromkeys(keys, 0))
    categories = defaultdict(Counter)
    cases = []
    for item in strategy["cases"]:
        c, v, decision = item["case"], item["validation"], item["decision"]
        validation[v["status"]] += 1
        decisions[decision] += 1
        category = c.get("category")
        category = category if isinstance(category, str) else "unclassified"
        rows = groups.get(c["id"], []) if decision == "approved" else []
        statuses = [r["status"] for r in rows]
        result = "untested"
        if decision == "approved":
            result = "failed" if "failed" in statuses else "passed" if statuses and all(x == "passed" for x in statuses) else "skipped"
        outcomes[result] += 1
        categories[category][result] += 1
        failures = [r for r in rows if r["status"] == "failed"]
        diagnosis = None
        if failures:
            error = str(failures[0].get("error_message") or "").lower()
            if "strict mode violation" in error:
                cause, suggestion = "The locator matched multiple elements.", "Reanalyze and choose a uniquely scoped control."
            elif "err_connection_refused" in error:
                cause, suggestion = "The browser reported a refused connection.", "Check the target service and port, then rerun."
            else:
                cause, suggestion = "Undetermined from the recorded failure.", "Replay these steps and compare the observed page or GET response with the approved expectation."
            diagnosis = dict(observation=failures[0]["title"], root_cause_evidence=cause,
                             proposed_next_step=suggestion, verified_fix=False,
                             potential_impact="The approved observation could not be verified in this run.",
                             defect_severity="Unassessed")
        cases.append(dict(id=c.get("id"), objective=c.get("objective"), expected=c.get("expected"),
                          category=category, risk=c.get("risk"), decision=decision, result=result,
                          validation=v, reproduction=[r["title"] for r in rows],
                          failures=failures, diagnosis=diagnosis))
    return dict(generated=len(cases), validation=dict(validation), decisions=dict(decisions),
                outcomes=dict(outcomes), categories=dict(categories), cases=cases, screenshots=screenshots,
                gaps=strategy["gaps"], analysis_id=strategy["analysis_id"], strategy_id=strategy["id"],
                diagnostic_guidance="A failed observation alone does not establish root cause. Compare the failing step and screenshot to current application evidence before proposing a fix.")

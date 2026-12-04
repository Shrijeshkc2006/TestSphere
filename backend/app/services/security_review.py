"""Offline evidence interface. An adapter receives previously collected records only."""
from urllib.parse import urlsplit


def security_review(report, archive_digest, imported=()):
    target = urlsplit(report["overview"]["target_url"])
    origin = f"{target.scheme}://{target.netloc}"
    scope = {"archive_sha256": archive_digest, "origin": origin}
    observations = []
    for ep in report["api_inventory"]["endpoints"]:
        contract = ep.get("contract") or {}
        if not (ep.get("auth_middlewares") or contract.get("ownership_filter")):
            continue
        observations.append({"classification": "source_observation", "method": ep["method"],
            "path": ep["path"], "evidence": ep.get("handler") or ep.get("source_file"),
            "guard": ep.get("auth_middlewares", []), "ownership_filter": contract.get("ownership_filter"),
            "observed_status": ep.get("observed_status"), "conclusion": "Policy enforcement requires reviewed role fixtures."})
    profiles = {"Semgrep":"source", "npm audit":"dependency", "pip-audit":"dependency", "OWASP ZAP":"passive"}
    evidence = []
    for record in imported:
        tool = record.get("tool")
        if (tool not in profiles or record.get("profile") != profiles[tool] or record.get("scope") != scope
                or not record.get("reference")):
            raise ValueError("External review evidence needs a matching target, archive, profile and report reference.")
        evidence.append({"tool": tool, "reference": str(record["reference"])[:300],
                         "classification": "external_observation_pending_review"})
    return {"scope": scope, "profiles": profiles, "source_observations": observations,
            "external_evidence": evidence, "confirmed_vulnerabilities": None,
            "runtime_policy_verification": "unavailable", "active_scanning": False}

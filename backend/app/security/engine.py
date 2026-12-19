"""Offline checks. Each record describes one narrow observation at one location."""
import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

CATEGORIES = {
    "headers": "Document response security headers",
    "sessions": "Session-like cookie attributes on document responses",
    "cors": "CORS headers on observed document responses",
    "tls": "Observed HTTPS certificate dates and mixed-content references",
    "api": "Same-origin API responses observed during ordinary browsing",
    "disclosure": "Credential-shaped markers and diagnostic signatures",
    "sql": "Dynamic query construction in uploaded source",
    "xss": "HTML rendering sinks in uploaded source",
    "traversal": "Request-derived file access in uploaded source",
    "dependencies": "Pinned packages against an optional local OSV snapshot",
}
NOTICE = "An automated assessment cannot guarantee the absence of vulnerabilities."
STATES = ("CONFIRMED", "POTENTIAL", "NOT_VULNERABLE", "NOT_TESTED", "NEEDS_REVIEW")
SEVERITIES = ("Critical", "High", "Medium", "Low", "Informational")


def record(category, title, state, evidence, location="", component="", impact="", fix="", severity="Informational", method="Recorded document metadata"):
    digest = hashlib.sha256(json.dumps([category, title, location, component, evidence]).encode()).hexdigest()[:18]
    if method == "Static pattern inspection":
        instructions = ["Open the previously analyzed source archive.", "Inspect "+(component or "the eligible source files")+" and trace the values used there."]
    elif method == "Offline exact version match":
        instructions = ["Compare the pinned package version with the local advisory snapshot.", evidence]
    else:
        instructions = ["Open the saved intelligence snapshot and locate the observation for "+(location or "this project")+".",
                        "Compare its recorded metadata with this condition: "+title+"."]
    return dict(id="SEC-"+digest, category=category, title=title, description=title, severity=severity,
                confidence="medium" if state in ("NEEDS_REVIEW", "POTENTIAL") else "high" if state != "NOT_TESTED" else "unavailable",
                affected_url=location, component=component, detection_method=method, evidence=evidence,
                reproduction_steps=instructions
                if state != "NOT_TESTED" else [],
                potential_impact=impact, recommended_remediation=fix, verification_status=state)


def gap(category, title, reason):
    return record(category,title,"NOT_TESTED",reason,method="Coverage limitation")


def origin(url):
    try:
        u = urlsplit(url or "")
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
            return None
        return (u.scheme, u.hostname.lower(), u.port or (443 if u.scheme=="https" else 80))
    except ValueError:
        return None


def safe_path(value):
    return isinstance(value, str) and re.fullmatch(r"/[a-zA-Z0-9_./~-]{0,180}",value) and "//" not in value and ".." not in value.split("/") and not re.search(r"[\w-]{40,}|AKIA[A-Z0-9]{16}", value)


HEADER_RULES = {
    "csp_script_policy": ("Content-Security-Policy", "A broad or missing script policy weakens defense against injected content.", "Review the enforcing script-src or default-src policy."),
    "frame_control": ("Framing policy", "Other sites may be able to embed this page.", "Review frame-ancestors or set an appropriate X-Frame-Options policy."),
    "nosniff": ("X-Content-Type-Options", "The browser may infer a resource type.", "Set X-Content-Type-Options to nosniff."),
    "referrer": ("Referrer-Policy", "Navigation may disclose more referring URL information than intended.", "Choose an explicit referrer policy suitable for the application."),
    "permissions": ("Permissions-Policy", "The document relies on browser defaults for feature permissions.", "Review browser features and restrict unneeded capabilities."),
    "hsts": ("Strict-Transport-Security", "The browser may allow a later HTTP connection.", "On production HTTPS, configure a positive max-age after checking domain coverage."),
}


def headers(doc):
    for key,(name,impact,fix) in HEADER_RULES.items():
        if key == "hsts" and not doc["https"]:
            yield record("headers",name,"NOT_TESTED","HSTS applies to HTTPS responses.",doc["path"])
            continue
        ok = doc.get(key)
        if not isinstance(ok,bool):
            continue
        yield record("headers",name,"NOT_VULNERABLE" if ok else "POTENTIAL",
                     "Baseline header condition observed." if ok else "Header absent or outside the recognized baseline.",
                     doc["path"],impact="" if ok else impact,fix="" if ok else fix,severity="Informational" if ok else "Low")


def sessions(doc):
    for i,c in enumerate(doc.get("cookies") or []):
        missing = []
        if not c["http_only"]:
            missing.append("HttpOnly")
        if doc["https"] and not c["secure"]:
            missing.append("Secure")
        if c["same_site"] == "unspecified":
            missing.append("explicit SameSite")
        if c["same_site"] == "none" and not c["secure"]:
            missing.append("Secure with SameSite=None")
        yield record("sessions","Session-like cookie attributes","POTENTIAL" if missing else "NOT_VULNERABLE",
                     "Missing "+", ".join(missing) if missing else "Expected attributes observed for this transport.",
                     doc["path"],f"Set-Cookie candidate {i+1}",
                     impact="Session protection depends on the cookie's use." if missing else "",
                     fix="Review the session cookie configuration and verify it on the deployed HTTPS site." if missing else "",
                     severity="Medium" if "HttpOnly" in missing else "Low" if missing else "Informational")


def cors(doc):
    broad = doc.get("cors_wildcard") or doc.get("cors_broad_methods") or doc.get("cors_all_headers")
    note = "Wildcard origin advertised." if doc.get("cors_wildcard") else "No wildcard origin observed."
    if doc.get("cors_credentials") and doc.get("cors_wildcard"):
        note += " Credentialed wildcard responses are rejected by conforming browsers."
    if doc.get("cors_broad_methods") or doc.get("cors_all_headers"):
        note += " Broad methods or headers were advertised."
    yield record("cors","Observed CORS configuration","NEEDS_REVIEW" if broad else "NOT_VULNERABLE",note,
                 doc["path"],impact="Public cross-origin access may be intentional." if broad else "",
                 fix="Compare the advertised settings with the intended clients." if broad else "")


def tls(doc):
    if not doc["https"]:
        yield record("tls","Certificate inspection","NOT_TESTED","HTTP document. No TLS handshake was observed.",doc["path"])
        return
    cert = doc.get("tls") or {}
    start,end,when = cert.get("starts"),cert.get("expires"),doc.get("captured_at")
    if all(isinstance(v,(float,int)) for v in (start,end,when)):
        ok = start <= when <= end
        yield record("tls","Certificate validity window at capture","NOT_VULNERABLE" if ok else "POTENTIAL",
                     "Capture time falls inside the certificate validity window." if ok else "Capture time falls outside the certificate validity window.",
                     doc["path"],fix="" if ok else "Inspect the installed certificate and the system clock.")
    else:
        yield record("tls","Certificate validity window","NOT_TESTED","Certificate dates were unavailable.",doc["path"])
    mixed = doc.get("mixed_content")
    yield record("tls","Insecure resource references","POTENTIAL" if mixed else "NOT_VULNERABLE",
                 "HTTP resource reference observed in the HTTPS document." if mixed else "Sampled resource tags contained no absolute HTTP reference.",
                 doc["path"],fix="Serve referenced resources over HTTPS." if mixed else "",severity="Low" if mixed else "Informational")


SOURCE_CHECKS = {
    "sql": ("Dynamic database call", "Review whether values reach query text and use parameter binding."),
    "xss": ("HTML rendering sink", "Trace the value to its source and prefer text rendering when markup is unnecessary."),
    "traversal": ("Request-derived file operand", "Use approved file identifiers and validate the resolved path within the intended directory."),
    "disclosure": ("Credential-shaped source marker", "Inspect the source locally. Rotate a real credential and remove it from distributed assets."),
}


def source_results(category, source):
    title,fix = SOURCE_CHECKS[category]
    if not source.get("files_reviewed"):
        yield gap(category,"Source pattern inspection","No eligible source files were inspected in this snapshot.")
        return
    candidates = [x for x in source.get("indicators",[]) if x.get("kind")==category]
    if not candidates:
        yield record(category,title,"NOT_VULNERABLE","No matching pattern in the bounded source sample.",method="Static pattern inspection")
    for x in candidates:
        yield record(category,title,"NEEDS_REVIEW","Local source matched the rule. Input control and reachability are unverified.",
                     component=f"{x['file']} line {x['line']}", impact="Impact depends on how the application uses this code.",
                     fix=fix,severity="Medium",method="Static pattern inspection")


def dependencies(source, filename):
    packages=source.get("packages") or []
    if not packages or not filename:
        yield gap("dependencies","Offline advisory matching",f"{len(packages)} pinned package records available. Both exact versions and a local advisory snapshot are required.")
        return
    try:
        if str(filename).replace(chr(92), "/").startswith("//") or "://" in str(filename):
            raise ValueError("A local file is required.")
        path=Path(filename)
        if path.stat().st_size > 16*1024*1024:
            raise ValueError()
        data=json.loads(path.read_text(encoding="utf-8"))
        stamp=datetime.fromisoformat(data["generated_at"].replace("Z","+00:00"))
        age=(datetime.now(timezone.utc)-stamp).days
        if not 0 <= age <= 30 or not isinstance(data["advisories"],list) or not data["advisories"]:
            raise ValueError()
        index={}
        for adv in data["advisories"]:
            if adv.get("withdrawn"):
                continue
            aid=adv["id"]
            if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}",aid):
                continue
            for a in adv.get("affected",[]):
                pkg=a["package"]
                name = pkg["name"]
                if pkg["ecosystem"] == "PyPI":
                    name = re.sub(r"[-_.]+", "-", name).lower()
                for ver in a.get("versions",[]):
                    index.setdefault((pkg["ecosystem"],name,ver),set()).add(aid)
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        yield gap("dependencies","Offline advisory matching","Local snapshot unavailable, malformed, empty, oversized, or over 30 days old.")
        return
    matches=0
    for p in packages:
        name = re.sub(r"[-_.]+", "-", p["name"]).lower() if p["ecosystem"] == "PyPI" else p["name"]
        for aid in sorted(index.get((p["ecosystem"],name,p["version"]),())):
            matches+=1
            yield record("dependencies","Pinned version listed in advisory","POTENTIAL",f"Exact version appears in {aid}.",
                         component=f"{p['ecosystem']} {p['name']} {p['version']}",impact="The installed version may contain an affected component.",
                         fix="Review the advisory and its patched versions; verify package usage.",severity="Medium",method="Offline exact version match")
    yield record("dependencies","Offline database coverage","NEEDS_REVIEW",f"Compared {len(packages)} records; {matches} exact advisory matches. Range-only advisories and packages outside this snapshot are unassessed.",method="Offline exact version match")


LIMITS = {
    "sql":"Input mutation and SQL exploitability were not tested.",
    "xss":"Reflection, storage and executable XSS were not tested.",
    "traversal":"File access and traversal behavior were not exercised.",
    "cors":"Arbitrary origins and preflight variations were not sent.",
    "sessions":"Logout, session invalidation, and access across identities were not exercised.",
    "tls":"Redirect behavior and independent hostname verification were not exercised.",
    "api":"Protected-resource access, method permutations and role enforcement were not exercised.",
}


def assess(category, report, target, advisory_file=None):
    baseline=report.get("baseline_security_evidence") or {}
    source=baseline.get("source") or {}
    target_origin=origin(target)
    docs=[{**d,"https":target_origin[0]=="https"} for d in baseline.get("documents",[])
          if target_origin and origin(d.get("origin"))==target_origin and safe_path(d.get("path"))]
    rows=[]
    if category in SOURCE_CHECKS:
        rows.extend(source_results(category,source))
    if category=="dependencies":
        rows.extend(dependencies(source,advisory_file))
    if category in ("headers","cors","sessions","tls","disclosure","api") and not docs:
        rows.append(gap(category,"Document observations","No scoped response evidence. Re-run Project Intelligence with a running URL."))
    for doc in docs:
        if category in DOCUMENT_CHECKS:
            rows.extend(DOCUMENT_CHECKS[category](doc))
        if category=="disclosure":
            markers=doc.get("disclosures",[])
            for name in markers:
                if name in ("stack trace signature","database error signature","credential-shaped marker"):
                    rows.append(record(category,"Public diagnostic or credential indicator","POTENTIAL",name,doc["path"],
                                       impact="Implementation details or credential material may be exposed.",fix="Review the rendered page locally and remove sensitive output.",severity="Medium"))
            if not markers:
                rows.append(record(category,"Public diagnostic indicators","NOT_VULNERABLE","No recognized signature in sampled visible text.",doc["path"]))
        if category=="api":
            for api in doc.get("api",[]):
                if not safe_path(api.get("path")):
                    continue
                status=api.get("status",0)
                rows.append(record(category,"Observed API response","NEEDS_REVIEW" if status>=500 else "NOT_VULNERABLE",
                                   f"Observed {api['method']} status {status}. Checked for server error status only.",api["path"],
                                   fix="Inspect server logs for the observed request." if status>=500 else "",method="Ordinary same-origin browser traffic"))
    if category=="sessions" and docs and not any(d.get("cookies") for d in docs):
        rows.append(gap(category,"Cookie attributes","No session-like Set-Cookie header observed on sampled documents."))
    if category=="api" and docs and not rows:
        rows.append(gap(category,"API responses","No same-origin API responses recorded."))
    if category in LIMITS:
        rows.append(gap(category,"Behavioral verification",LIMITS[category]))
    return list({r["id"]:r for r in rows}.values())


DOCUMENT_CHECKS={"headers":headers,"cors":cors,"sessions":sessions,"tls":tls}


def summarize(results):
    findings=[f for rows in results.values() for f in rows]
    counts=Counter(f["verification_status"] for f in findings)
    issues=[f for f in findings if f["verification_status"] in ("POTENTIAL","NEEDS_REVIEW","CONFIRMED")]
    severity=Counter(f["severity"] for f in issues)
    return dict(categories={k:dict(Counter(r["verification_status"] for r in rows)) for k,rows in results.items()},
                states={k:counts[k] for k in STATES}, checks_performed=len(findings)-counts["NOT_TESTED"],
                severity={k:severity[k] for k in SEVERITIES}, informational_findings=severity["Informational"],
                findings=findings, limitations=sorted({r["evidence"] for r in findings if r["verification_status"]=="NOT_TESTED"}),
                notice=NOTICE, mode="offline", ai_calls=0, assessment_requests=0)

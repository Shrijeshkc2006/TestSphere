"""Collect bounded source indicators without storing source snippets or secret values."""
import json
import re
from pathlib import PurePosixPath

SOURCE_RULES = {
    "sql": re.compile(r"\.(?:execute|executemany)\s*\(\s*f[\"']|\.(?:query|execute)\s*\(\s*`[^\n`]*\$\{", re.I),
    "xss": re.compile(r"\.innerHTML\s*=|dangerouslySetInnerHTML\s*=|\.insertAdjacentHTML\s*\("),
    "traversal": re.compile(r"(?:sendFile|send_file|FileResponse|open)\s*\([^\n)]{0,100}(?:req\.(?:query|params)|request\.(?:args|GET))"),
    "disclosure": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\bAKIA[A-Z0-9]{16}\b"),
}
PACKAGE = re.compile(r"(?:@[a-z0-9._-]+/)?[a-z0-9._-]{1,100}", re.I)
VERSION = re.compile(r"[\w.+-]{1,64}")


def source_indicators(relative, content):
    location = str(PurePosixPath(relative))
    if not re.fullmatch(r"[\w./ -]{1,200}", location) or ".." in PurePosixPath(location).parts:
        return []
    if re.search(r"AKIA[A-Z0-9]{16}|[\w-]{40,}", location):
        location = "(redacted filename)"
    result = []
    for kind, rule in SOURCE_RULES.items():
        match = rule.search(content)
        if match:
            result.append({"kind": kind, "file": location, "line": content.count("\n", 0, match.start()) + 1})
    return result


def pinned_packages(filename, content):
    if filename == "package-lock.json":
        try:
            packages = json.loads(content).get("packages") or {}
        except (ValueError, AttributeError):
            return []
        if not isinstance(packages, dict):
            return []
        rows = [("npm", key.rsplit("node_modules/", 1)[1], pkg.get("version"))
                for key, pkg in packages.items() if "node_modules/" in key and isinstance(pkg, dict)]
    else:
        rows = [("PyPI", m[1], m[2]) for m in re.finditer(r"(?m)^\s*([\w.-]+)==([\w.+-]+)\s*(?:#.*)?$", content)]
    return [{"ecosystem": eco, "name": name, "version": ver} for eco, name, ver in rows
            if PACKAGE.fullmatch(name) and isinstance(ver, str) and VERSION.fullmatch(ver)][:1000]

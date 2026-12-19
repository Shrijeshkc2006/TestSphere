"""
Local static source-code analysis engine (Stages 1 & 2).

Safely inspects an extracted ZIP source tree WITHOUT executing any project code
and WITHOUT reading secret .env files. Extracts deterministic, evidence-backed:
- Project name, folder structure, key files & language counts
- Frameworks, libraries, dependencies & versions
- Frontend/backend entry points & scripts
- Frontend component hierarchy (parent -> child imports + route propagation)
- Frontend routes, UI elements & action callers
- Backend routes, auth middleware signals & controller-to-DB-model links
- Database models & schema relationships
- Existing tests/testing frameworks & environment config filenames (no secrets)
- Explicit evidence vs inferred assumptions & static limitations
"""
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from app.services.upload_service import (
    _SKIP_EXTRACTION_DIRS,
    _is_secret_env_file,
    normalize_project_root,
)

_MAX_FILES_TO_SCAN = 1200
_MAX_FILE_READ_BYTES = 512 * 1024

_LANG_BY_EXT = {
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".jsx": "React JSX",
    ".ts": "TypeScript",
    ".tsx": "React TSX",
    ".py": "Python",
    ".pyi": "Python",
    ".vue": "Vue",
    ".svelte": "Svelte",
    ".astro": "Astro",
    ".html": "HTML",
    ".htm": "HTML",
    ".css": "CSS",
    ".scss": "SCSS",
    ".sass": "Sass",
    ".less": "Less",
    ".prisma": "Prisma Schema",
    ".sql": "SQL",
    ".graphql": "GraphQL",
    ".gql": "GraphQL",
    ".md": "Markdown",
    ".mdx": "MDX",
    ".json": "JSON",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".toml": "TOML",
}

_CODE_EXTS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".py", ".vue", ".svelte", ".astro", ".html", ".htm"}

_ROUTE_TAG = re.compile(r"</Route\s*>|<Route\b((?:[^>{]|\{(?:[^{}]|\{[^{}]*\})*\})*)>", re.S)
_ROUTER_OBJ_RE = re.compile(r"""\{\s*path\s*:\s*["'`]([^"'`]+)["'`][^{}]*?(?:element\s*:\s*<([\w$.]+)|Component\s*:\s*([\w$.]+))""")


def _control_contracts(content):
    """Inspect attributed JSX event handlers. A greater-than inside an arrow is not a tag end."""
    contracts = {}
    query_keys = set(re.findall(r"""\.set\(\s*['"]([\w-]+)['"]""", content)) if "URLSearchParams" in content else set()
    for match in re.finditer(r"<(?:input|select|button|textarea|form)\b", content):
        depth, quote = 0, None
        for i in range(match.end(), min(len(content), match.end()+6000)):
            ch = content[i]
            if quote:
                if ch == quote and content[i-1] != "\\":
                    quote = None
            elif ch in ("'", '"', chr(96)):
                quote = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            elif ch == ">" and not depth:
                attrs = content[match.end():i]
                tid = _TESTID_LITERAL_RE.search(attrs)
                events = re.findall(r"\b(on(?:Change|Click|Submit|Input))\s*=", attrs)
                if tid and events:
                    keys = set(re.findall(r"[{,]\s*(\w+)\s*:", attrs))
                    contracts[tid[1]] = {"events": events, "query_keys_in_handler": sorted(query_keys & keys),
                                         "source_line": content.count("\n", 0, match.start())+1}
                break
    return contracts


def _jsx_routes(content):
    parents = [("", [])]
    for tag in _ROUTE_TAG.finditer(content):
        attrs = tag.group(1)
        if attrs is None:
            if len(parents) > 1:
                parents.pop()
            continue
        match = re.search(r"""\bpath\s*=\s*["']([^"']+)["']""", attrs)
        path, guards = parents[-1]
        if match:
            value = match[1]
            path = value if value.startswith("/") else path.rstrip("/") + "/" + value
        names = re.findall(r"<([A-Z][\w.]*)\b", attrs)
        wrappers = guards + [name for name in names if re.search("Guard|Protected|Require", name)]
        if "requireAdmin" in attrs:
            wrappers = wrappers + ["requireAdmin"]
        if match or re.search(r"\bindex\b", attrs):
            yield path or "/", names[-1] if names else None, wrappers
        if not attrs.rstrip().endswith("/"):
            parents.append((path, wrappers))

_TESTID_LITERAL_RE = re.compile(r"""data-testid\s*=\s*["']([A-Za-z0-9_.:-]+)["']""")
_TESTID_TEMPLATE_RE = re.compile(r"""data-testid\s*=\s*\{`([^`]+)`\}""")
_LINK_TO_RE = re.compile(r"""<(?:Link|NavLink)\b[^>]*to\s*=\s*["']([^"']+)["']""")
_ANCHOR_HREF_RE = re.compile(r"""<a\b[^>]*href\s*=\s*["']([^"']+)["']""")
_BUTTON_RE = re.compile(r"""<button\b([^>]*)>(.*?)</button>""", re.DOTALL | re.IGNORECASE)
_INPUT_RE = re.compile(r"""<(input|select|textarea)\b([^>]*)/?>""", re.IGNORECASE | re.DOTALL)
_FORM_RE = re.compile(r"""<form\b([^>]*)>""", re.IGNORECASE)
_ATTR_RE = re.compile(r"""([a-zA-Z_:][-a-zA-Z0-9_.:]*)\s*=\s*(?:"([^"]*)"|'([^']*)'|\{[`"']([^`"']*)[`"']\})""")
_COMPONENT_DECL_RE = re.compile(
    r"(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:function\s+([A-Z][A-Za-z0-9_]*)\s*\(|const\s+([A-Z][A-Za-z0-9_]*)\s*=\s*(?:\([^)]*\)|[A-Za-z0-9_]+)\s*=>)"
)
_ES_IMPORT_RE = re.compile(
    r"""(?:import\s+(?:[\s\S]{1,180}?)\s+from\s+|require\(\s*)["'](\.\.?/[^"'\n]+)["']"""
)
_EXPRESS_USE_RE = re.compile(
    r"""(?:app|router)\.use\(\s*["']([^"']+)["']\s*,\s*([A-Za-z0-9_]+)\s*\)"""
)
_EXPRESS_ROUTER_AUTH_RE = re.compile(
    r"""\b(router|app)\.use\(\s*(?:["']([^"']*)["']\s*,\s*)?"""
    r"""(auth|authenticate|requireAuth|requireAdmin|verifyToken|protect)(?=\s*[,)])"""
)


def _express_guards_before(source, router, path):
    guards = []
    for owner, prefix, guard in _EXPRESS_ROUTER_AUTH_RE.findall(source):
        root = prefix.rstrip("/")
        if owner == router and (not root or path == root or path.startswith(root + "/")):
            guards.append(guard)
    return guards
_EXPRESS_ROUTE_RE = re.compile(
    r"""\b(app|router)\.(get|post|put|patch|delete|options|head)\(\s*["']([^"']+)["']([^\n)]*(?:\n[^\n)]{0,160}){0,3})""",
    re.IGNORECASE,
)
_FASTAPI_PREFIX_RE = re.compile(r"""APIRouter\([^)]*prefix\s*=\s*["']([^"']+)["']""")
_FASTAPI_INCLUDE_RE = re.compile(
    r"""include_router\(\s*([A-Za-z0-9_.]+)[^)]*prefix\s*=\s*["']([^"']+)["']"""
)
_FASTAPI_ROUTE_RE = re.compile(
    r"""@(?:app|router|[a-zA-Z0-9_]+_router)\.(get|post|put|patch|delete)\(\s*["']([^"']+)["']([^\n)]*(?:\n[^\n)]{0,160}){0,3})""",
    re.IGNORECASE,
)
_FLASK_ROUTE_RE = re.compile(
    r"""@[a-zA-Z0-9_]+\.route\(\s*["']([^"']+)["'](?:[^)]*methods\s*=\s*\[([^\]]+)\])?"""
)
_FETCH_CALL_RE = re.compile(
    r"""fetch\(\s*[`"'`]([^`"'\n]+)[`"'`](?:\s*,\s*(\{[^;]{0,240}\}))?""",
    re.DOTALL,
)
_CLIENT_CALL_RE = re.compile(
    r"""\b(axios|api|apiClient|http|client)\.(get|post|put|patch|delete)\(\s*[`"'`]([^`"'\n]+)[`"'`]""",
    re.IGNORECASE,
)
_PRISMA_MODEL_RE = re.compile(r"""model\s+([A-Za-z0-9_]+)\s*\{([^}]*)\}""", re.DOTALL)
_PRISMA_QUERY_RE = re.compile(r"""prisma\.([a-zA-Z0-9_]+)\.(?:find|create|update|delete|upsert|count|aggregate)""")
_PY_MODEL_RE = re.compile(r"""class\s+([A-Za-z0-9_]+)\s*\([^)]*Base[^)]*\):([\s\S]{0,1200}?)(?=\nclass\s|\Z)""")
_PY_TABLENAME_RE = re.compile(r"""__tablename__\s*=\s*["']([^"']+)["']""")
_SQL_TABLE_RE = re.compile(r"""CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`"']?([A-Za-z0-9_]+)[`"']?""", re.IGNORECASE)
_ENV_REF_RE = re.compile(r"""(?:process\.env\.|import\.meta\.env\.|os\.(?:environ|getenv)\[?\s*["']?)([A-Z][A-Z0-9_]{1,50})""")
_AUTH_HINT_RE = re.compile(r"\b(authenticate\w*|requireAuth\w*|requireAdmin\w*|verifyToken|protect|get_current_user|jwtRequired)\b")


def _iter_source_files(project_root: Path) -> List[Path]:
    files: List[Path] = []
    for root, dirs, filenames in os.walk(project_root):
        dirs[:] = sorted(
            d for d in dirs
            if d not in _SKIP_EXTRACTION_DIRS
            and d not in ("dist", "build", ".next", ".nuxt", "coverage", "out")
            and not d.startswith(".")
        )
        for fname in sorted(filenames):
            rel_parts = Path(root).relative_to(project_root).parts
            joined = "/".join((*rel_parts, fname))
            if _is_secret_env_file(joined):
                continue
            files.append(Path(root) / fname)
            if len(files) >= _MAX_FILES_TO_SCAN:
                return files
    return files


def _read_text_safe(path: Path) -> str:
    try:
        if path.stat().st_size > _MAX_FILE_READ_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _parse_attrs(attr_str: str) -> Dict[str, str]:
    attrs: Dict[str, str] = {}
    for m in _ATTR_RE.finditer(attr_str):
        val = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else m.group(4))
        if val is not None:
            attrs[m.group(1)] = val.strip()
    return attrs


def _clean_jsx_text(raw: str) -> str:
    stripped = re.sub(r"<[^>]+>", " ", raw)
    stripped = re.sub(r"\{[^}]*\}", " ", stripped)
    cleaned = re.sub(r"\s+", " ", stripped).strip()
    return cleaned[:100]


def _parse_requirements_txt(content: str, source_file: str) -> List[Dict[str, str]]:
    deps: List[Dict[str, str]] = []
    for raw_line in content.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        m = re.match(r"^([A-Za-z0-9_.\-\[\]]+)\s*([=<>!~]=?.*)?$", line)
        if m:
            deps.append({
                "name": m.group(1),
                "version": (m.group(2) or "*").strip(),
                "scope": "python",
                "source_file": source_file,
            })
    return deps


def _parse_pyproject_toml(content: str, source_file: str) -> Tuple[Optional[str], List[Dict[str, str]]]:
    proj_name: Optional[str] = None
    deps: List[Dict[str, str]] = []
    m_name = re.search(r'(?m)^name\s*=\s*["\']([^"\']+)["\']', content)
    if m_name:
        proj_name = m_name.group(1)
    dep_block = re.search(r"dependencies\s*=\s*\[(.*?)\]", content, re.DOTALL)
    if dep_block:
        for item in re.findall(r'["\']([^"\']+)["\']', dep_block.group(1)):
            m = re.match(r"^([A-Za-z0-9_.\-\[\]]+)\s*(.*)$", item.strip())
            if m:
                deps.append({
                    "name": m.group(1),
                    "version": (m.group(2) or "*").strip(),
                    "scope": "python",
                    "source_file": source_file,
                })
    return proj_name, deps


def _build_bounded_tree(project_root: Path, max_depth: int = 4) -> Dict[str, Any]:
    def _walk(p: Path, depth: int) -> Any:
        if depth <= 0:
            return "..."
        if p.is_file():
            try:
                return p.stat().st_size
            except OSError:
                return 0
        tree: Dict[str, Any] = {}
        try:
            children = sorted(p.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower()))
        except OSError:
            return tree
        for child in children[:60]:
            if child.name in _SKIP_EXTRACTION_DIRS or child.name in ("dist", "build", ".next"):
                tree[child.name] = "[skipped]"
                continue
            if child.name.startswith(".") and not child.name.lower().startswith(".env.") and child.name not in (".gitignore",):
                continue
            if _is_secret_env_file(child.name):
                continue
            tree[child.name] = _walk(child, depth - 1)
        if len(children) > 60:
            tree["..."] = f"+{len(children) - 60} more"
        return tree

    return _walk(project_root, max_depth)


def _join_route_prefix(prefix: str, route: str) -> str:
    p = (prefix or "").strip().rstrip("/")
    r = (route or "").strip()
    if not r or r == "/":
        return p or "/"
    if not r.startswith("/"):
        r = "/" + r
    if not p:
        return r
    return f"{p}{r}"


def _resolve_relative_import(source_rel: str, spec: str, rel_set: Set[str]) -> Optional[str]:
    base_dir = Path(source_rel).parent
    raw_target = (base_dir / spec).as_posix()
    # Clean `.` and `..` segments cleanly
    parts: List[str] = []
    for seg in raw_target.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts:
                parts.pop()
        else:
            parts.append(seg)
    norm = "/".join(parts)
    candidates = [norm]
    if not Path(norm).suffix:
        for ext in (".jsx", ".tsx", ".js", ".ts", ".mjs"):
            candidates.append(f"{norm}{ext}")
            candidates.append(f"{norm}/index{ext}")
    for cand in candidates:
        if cand in rel_set:
            return cand
    return None


def _normalize_client_api_path(raw_path: str, api_base_prefix: str = "") -> Optional[str]:
    url_str = raw_path.strip()
    if not url_str:
        return None
    if url_str.startswith(("http://", "https://")):
        url_str = re.sub(r"^https?://[^/]+", "", url_str)
    if not url_str.startswith("/"):
        return None
    # Remove query string and normalize template literals
    url_str = url_str.split("?", 1)[0]
    url_str = re.sub(r"\$\{[^}]+\}", ":param", url_str)
    if api_base_prefix and not url_str.startswith(api_base_prefix):
        if api_base_prefix == "/api" and not url_str.startswith("/api"):
            url_str = _join_route_prefix("/api", url_str)
    if "api" in url_str.lower():
        return url_str
    if api_base_prefix:
        return _join_route_prefix(api_base_prefix, url_str)
    return None


def analyze_source_directory(
    raw_root: Path,
    extraction_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Perform thorough deterministic static source analysis on `raw_root`.
    Never executes uploaded code and never extracts/reads secret `.env` files.
    """
    project_root = normalize_project_root(raw_root)
    files = _iter_source_files(project_root)
    rel_paths = [f.relative_to(project_root).as_posix() for f in files]
    rel_set = set(rel_paths)

    lang_counts: Counter[str] = Counter()
    module_counts: Counter[str] = Counter()
    dependencies: List[Dict[str, str]] = []
    scripts: Dict[str, str] = {}
    frameworks_evidence: Dict[str, List[str]] = defaultdict(list)
    entry_points: List[Dict[str, str]] = []
    env_example_files: List[str] = []
    env_var_names: Set[str] = set()
    test_files: List[str] = []
    testing_frameworks: Set[str] = set()

    routes: List[Dict[str, Any]] = []
    seen_routes: Set[Tuple[str, str]] = set()
    ui_components: List[Dict[str, Any]] = []
    ui_elements: List[Dict[str, Any]] = []
    nav_links: List[Dict[str, str]] = []
    seen_nav_links: Set[Tuple[str, str]] = set()
    static_testids: Set[str] = set()
    dynamic_testid_patterns: Set[str] = set()

    express_mounts: Dict[str, str] = {}
    express_import_map: Dict[str, str] = {}
    file_imports: Dict[str, List[str]] = defaultdict(list)
    file_prisma_models: Dict[str, Set[str]] = defaultdict(set)
    file_py_models: Dict[str, Set[str]] = defaultdict(set)
    file_api_calls: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    raw_backend_endpoints: List[Dict[str, Any]] = []
    frontend_api_calls: List[Dict[str, Any]] = []
    seen_api_calls: Set[Tuple[str, str, str]] = set()

    db_models: List[Dict[str, Any]] = []
    auth_signals: List[str] = []
    evidence: List[str] = []
    assumptions: List[str] = []
    limitations: List[str] = []

    package_names: List[Tuple[int, str, Optional[str]]] = []
    readme_title: Optional[str] = None
    html_titles: List[str] = []
    package_manager = "npm"

    rel_set_lower = {p.lower() for p in rel_paths}
    if any(p.endswith("pnpm-lock.yaml") for p in rel_set_lower):
        package_manager = "pnpm"
    elif any(p.endswith("yarn.lock") for p in rel_set_lower):
        package_manager = "yarn"
    elif any(p.endswith("poetry.lock") for p in rel_set_lower):
        package_manager = "poetry"
    elif any(p.endswith("uv.lock") for p in rel_set_lower):
        package_manager = "uv"
    elif not any(p.endswith("package.json") for p in rel_set_lower) and any(
        p.endswith(("requirements.txt", "pyproject.toml")) for p in rel_set_lower
    ):
        package_manager = "pip"

    from app.security.source import pinned_packages, source_indicators
    security_source = {"indicators": [], "packages": [], "files_reviewed": 0}
    # First pass: manifests, lockfiles, README, HTML shells, DB schemas
    for fpath in files:
        rel = fpath.relative_to(project_root).as_posix()
        top_dir = rel.split("/")[0] if "/" in rel else "(root)"
        module_counts[top_dir] += 1
        ext = fpath.suffix.lower()
        if ext in _LANG_BY_EXT:
            lang_counts[_LANG_BY_EXT[ext]] += 1

        lower_name = fpath.name.lower()

        if lower_name.startswith(".env.") and lower_name.endswith((".example", ".sample", ".template")):
            env_example_files.append(rel)
            content = _read_text_safe(fpath)
            for line in content.splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    env_var_names.add(line.split("=", 1)[0].strip())

        if lower_name in ("package-lock.json", "requirements.txt") and len(security_source["packages"]) < 1000:
            remaining = 1000 - len(security_source["packages"])
            security_source["packages"].extend(pinned_packages(lower_name, _read_text_safe(fpath))[:remaining])
        if lower_name == "package.json":
            content = _read_text_safe(fpath)
            try:
                pkg = json.loads(content)
            except json.JSONDecodeError:
                pkg = {}
            if isinstance(pkg, dict):
                if pkg.get("name"):
                    package_names.append((len(Path(rel).parts), str(pkg["name"]), pkg.get("description")))
                for sc_k, sc_v in (pkg.get("scripts") or {}).items():
                    if isinstance(sc_v, str):
                        prefix = "" if "/" not in rel else f"{rel.rsplit('/', 1)[0]}:"
                        scripts[f"{prefix}{sc_k}"] = sc_v
                all_pkg_deps: Dict[str, str] = {}
                for scope_key, scope_name in (("dependencies", "runtime"), ("devDependencies", "dev")):
                    dep_map = pkg.get(scope_key) or {}
                    if isinstance(dep_map, dict):
                        for d_name, d_ver in dep_map.items():
                            all_pkg_deps[d_name] = str(d_ver)
                            dependencies.append({
                                "name": str(d_name),
                                "version": str(d_ver),
                                "scope": scope_name,
                                "source_file": rel,
                            })
                dep_keys = set(all_pkg_deps.keys())
                for pkg_key, fw_label in (
                    ("react", "React"),
                    ("vite", "Vite"),
                    ("next", "Next.js"),
                    ("vue", "Vue"),
                    ("@angular/core", "Angular"),
                    ("svelte", "Svelte"),
                    ("express", "Express"),
                    ("fastify", "Fastify"),
                    ("@nestjs/core", "NestJS"),
                    ("prisma", "Prisma"),
                    ("@prisma/client", "Prisma"),
                    ("react-router-dom", "React Router"),
                    ("tailwindcss", "Tailwind CSS"),
                    ("axios", "Axios"),
                ):
                    if pkg_key in dep_keys:
                        frameworks_evidence[fw_label].append(f"{rel} ({pkg_key})")
                for test_pkg, tf_label in (
                    ("@playwright/test", "Playwright"),
                    ("playwright", "Playwright"),
                    ("vitest", "Vitest"),
                    ("jest", "Jest"),
                    ("cypress", "Cypress"),
                    ("@testing-library/react", "React Testing Library"),
                ):
                    if test_pkg in dep_keys:
                        testing_frameworks.add(tf_label)
                        evidence.append(f"Testing dependency '{test_pkg}' found in {rel}")

        elif lower_name == "requirements.txt":
            content = _read_text_safe(fpath)
            py_deps = _parse_requirements_txt(content, rel)
            dependencies.extend(py_deps)
            dep_lower = {d["name"].lower() for d in py_deps}
            for py_pkg, fw_label in (
                ("fastapi", "FastAPI"),
                ("django", "Django"),
                ("flask", "Flask"),
                ("sqlalchemy", "SQLAlchemy"),
                ("pydantic", "Pydantic"),
            ):
                if any(py_pkg in n for n in dep_lower):
                    frameworks_evidence[fw_label].append(f"{rel} ({py_pkg})")
            if any("pytest" in n for n in dep_lower):
                testing_frameworks.add("Pytest")
            if any("playwright" in n for n in dep_lower):
                testing_frameworks.add("Playwright")

        elif lower_name == "pyproject.toml":
            content = _read_text_safe(fpath)
            py_name, py_deps = _parse_pyproject_toml(content, rel)
            if py_name:
                package_names.append((len(Path(rel).parts), py_name, None))
            dependencies.extend(py_deps)
            for fw_kw, fw_label in (("fastapi", "FastAPI"), ("django", "Django"), ("flask", "Flask")):
                if re.search(rf"(?i)\b{fw_kw}\b", content):
                    frameworks_evidence[fw_label].append(rel)
            if re.search(r"(?i)\bpytest\b", content):
                testing_frameworks.add("Pytest")

        elif lower_name.endswith(".prisma"):
            content = _read_text_safe(fpath)
            frameworks_evidence["Prisma"].append(rel)
            model_names_in_file = {m.group(1) for m in _PRISMA_MODEL_RE.finditer(content)}
            for m in _PRISMA_MODEL_RE.finditer(content):
                fields: List[str] = []
                constraints = []
                relationships: List[Dict[str, str]] = []
                for ln in m.group(2).splitlines():
                    s = ln.strip()
                    if s.startswith(("@@unique", "@@id")):
                        constraints.append(s[:180])
                    if not s or s.startswith(("//", "@@")):
                        continue
                    parts = s.split()
                    if len(parts) >= 2:
                        fname, ftype = parts[0], parts[1]
                        fields.append(fname)
                        if "@unique" in s or "@id" in s:
                            constraints.append(fname + (" primary key" if "@id" in s else " unique"))
                        clean_type = ftype.rstrip("[]?")
                        if clean_type in model_names_in_file and clean_type != m.group(1):
                            relationships.append({
                                "field": fname,
                                "target_model": clean_type,
                                "kind": "many" if ftype.endswith("[]") else "relation",
                                "constraint": s[s.index("@relation"):][:220] if "@relation" in s else None,
                            })
                db_models.append({
                    "name": m.group(1),
                    "orm": "Prisma",
                    "constraints": constraints,
                    "provider": next(iter(re.findall(r'datasource\s+\w+\s*\{[^}]*?provider\s*=\s*"([\w]+)"', content)), None),
                    "source_file": rel,
                    "fields": fields[:25],
                    "relationships": relationships,
                })

        elif ext == ".sql":
            # Avoid duplicating SQL migration tables when Prisma/ORM schema files already define canonical models
            is_migration_sql = "/migrations/" in f"/{rel.lower()}" or "\\migrations\\" in rel.lower()
            if not is_migration_sql:
                content = _read_text_safe(fpath)
                for m in _SQL_TABLE_RE.finditer(content):
                    db_models.append({
                        "name": m.group(1),
                        "orm": "SQL",
                        "source_file": rel,
                        "fields": [],
                        "relationships": [],
                    })

        elif lower_name in ("readme.md", "readme.txt", "readme"):
            content = _read_text_safe(fpath)
            for ln in content.splitlines():
                s = ln.strip()
                if s.startswith("# "):
                    readme_title = s[2:].strip()[:120]
                    break

        elif lower_name == "index.html":
            content = _read_text_safe(fpath)
            m_title = re.search(r"<title[^>]*>(.*?)</title>", content, re.IGNORECASE | re.DOTALL)
            if m_title:
                t = re.sub(r"\s+", " ", m_title.group(1)).strip()
                if t:
                    html_titles.append(t)
            entry_points.append({"kind": "html_entry", "path": rel, "role": "HTML Shell / SPA Root"})

        if (
            re.search(r"(^|/)(tests?|__tests__|e2e|spec)(/|$)", rel, re.IGNORECASE)
            or re.search(r"\.(test|spec)\.[a-z0-9]+$", lower_name)
            or lower_name.startswith("test_")
            or "playwright.config" in lower_name
            or lower_name == "pytest.ini"
        ):
            test_files.append(rel)
            if "playwright" in lower_name:
                testing_frameworks.add("Playwright")
            if "pytest" in lower_name or lower_name.startswith("test_"):
                testing_frameworks.add("Pytest")

    package_names.sort(key=lambda item: item[0])
    chosen_name = project_root.name if project_root.name and not project_root.name.startswith("ts_") else "Analyzed Project"
    project_desc: Optional[str] = None
    generic_names = {"frontend", "backend", "client", "server", "app", "web", "src", "api"}
    for _, pname, pdesc in package_names:
        if pname.lower() not in generic_names:
            chosen_name = pname
            project_desc = pdesc
            break
    if not project_desc and package_names:
        project_desc = package_names[0][2]
    if (chosen_name == "Analyzed Project" or chosen_name.lower() in generic_names) and readme_title:
        chosen_name = readme_title

    # Map lowercase model names to canonical DB model names for backend-to-model linking
    model_name_lookup: Dict[str, str] = {m["name"].lower(): m["name"] for m in db_models}
    component_by_file: Dict[str, Dict[str, Any]] = {}

    # Second pass: inspect code files
    for fpath in files:
        ext = fpath.suffix.lower()
        if ext not in _CODE_EXTS:
            continue
        rel = fpath.relative_to(project_root).as_posix()
        is_test_file = rel in test_files
        content = _read_text_safe(fpath)
        if not content:
            continue

        if not is_test_file:
            security_source["files_reviewed"] += 1
            if len(security_source["indicators"]) < 240:
                security_source["indicators"].extend(source_indicators(rel, content))
        for env_m in _ENV_REF_RE.finditer(content):
            env_var_names.add(env_m.group(1))

        if is_test_file:
            continue

        lower_rel = rel.lower()
        base = fpath.name.lower()
        if base in ("main.jsx", "main.tsx", "main.js", "main.ts", "index.jsx", "index.tsx", "app.jsx", "app.tsx"):
            if "test" not in lower_rel:
                entry_points.append({"kind": "frontend_entry", "path": rel, "role": "Frontend Application Entry"})
        elif base in ("server.js", "server.ts", "app.js", "app.ts", "index.js", "main.py"):
            if any(k in content for k in ("app.listen", "createServer", "FastAPI(", "Flask(", "create_app", "express()")):
                entry_points.append({"kind": "backend_entry", "path": rel, "role": "Backend Server Entry"})

        # Collect relative JS/TS imports for hierarchy & controller resolution
        for es_m in _ES_IMPORT_RE.finditer(content):
            resolved_target = _resolve_relative_import(rel, es_m.group(1), rel_set)
            if resolved_target:
                file_imports[rel].append(resolved_target)

        if ext == ".py":
            for m in _PY_MODEL_RE.finditer(content):
                t_m = _PY_TABLENAME_RE.search(m.group(2))
                tname = t_m.group(1) if t_m else m.group(1).lower()
                fks = [
                    {"field": fk, "target_model": fk, "kind": "foreign_key"}
                    for fk in re.findall(r'ForeignKey\(\s*["\']([^"\'.]+)', m.group(2))
                ]
                fields = re.findall(r"(?m)^\s{4}([a-zA-Z_][a-zA-Z0-9_]*)\s*(?::|=)", m.group(2))
                db_models.append({
                    "name": m.group(1),
                    "table": tname,
                    "orm": "SQLAlchemy",
                    "source_file": rel,
                    "fields": fields[:25],
                    "relationships": fks,
                })
                model_name_lookup[m.group(1).lower()] = m.group(1)

            # Track model mentions in Python files for route -> model correlation
            for mod_low, mod_canon in model_name_lookup.items():
                if re.search(rf"\b{re.escape(mod_canon)}\b", content):
                    file_py_models[rel].add(mod_canon)

            router_prefix_m = _FASTAPI_PREFIX_RE.search(content)
            file_prefix = router_prefix_m.group(1) if router_prefix_m else ""
            for inc_m in _FASTAPI_INCLUDE_RE.finditer(content):
                express_mounts[inc_m.group(1).split(".")[0]] = inc_m.group(2)
            for rt_m in _FASTAPI_ROUTE_RE.finditer(content):
                extra_sig = rt_m.group(3) or ""
                auth_hits = _AUTH_HINT_RE.findall(extra_sig)
                raw_backend_endpoints.append({
                    "method": rt_m.group(1).upper(),
                    "path": _join_route_prefix(file_prefix, rt_m.group(2)),
                    "source_file": rel,
                    "framework": "FastAPI",
                    "raw_path": rt_m.group(2),
                    "auth_required": bool(auth_hits),
                    "auth_middlewares": sorted(set(auth_hits)),
                })
            for fl_m in _FLASK_ROUTE_RE.finditer(content):
                methods_raw = fl_m.group(2) or '"GET"'
                for meth in re.findall(r"[A-Za-z]+", methods_raw):
                    raw_backend_endpoints.append({
                        "method": meth.upper(),
                        "path": fl_m.group(1),
                        "source_file": rel,
                        "framework": "Flask",
                        "raw_path": fl_m.group(1),
                        "auth_required": False,
                        "auth_middlewares": [],
                    })
        else:
            # Capture Prisma queries (`prisma.product.findMany(...)`)
            for pm in _PRISMA_QUERY_RE.finditer(content):
                m_canon = model_name_lookup.get(pm.group(1).lower(), pm.group(1).capitalize())
                file_prisma_models[rel].add(m_canon)

            # Router variable imports + mounts + file-wide auth middleware (`router.use(authenticate)`)
            for imp_m in re.finditer(
                r"""(?:import\s+([A-Za-z0-9_]+)\s+from\s+|(?:const|let|var)\s+([A-Za-z0-9_]+)\s*=\s*require\()\s*["']([^"']+)["']""",
                content,
            ):
                var_name = imp_m.group(1) or imp_m.group(2)
                imp_path = imp_m.group(3)
                if var_name and imp_path:
                    stem = Path(imp_path).stem.lower()
                    express_import_map[var_name] = stem



            for use_m in _EXPRESS_USE_RE.finditer(content):
                mount_path, handler_var = use_m.group(1), use_m.group(2)
                express_mounts[handler_var] = mount_path
                if handler_var in express_import_map:
                    express_mounts[express_import_map[handler_var]] = mount_path

            file_stem = fpath.stem.lower()
            guessed_prefix = express_mounts.get(file_stem, "")
            route_matches = list(_EXPRESS_ROUTE_RE.finditer(content))
            for index, er_m in enumerate(route_matches):
                obj_name, meth, route_path, tail_sig = (
                    er_m.group(1), er_m.group(2).upper(), er_m.group(3), er_m.group(4) or ""
                )
                prefix = guessed_prefix if obj_name == "router" else ""
                full_path = _join_route_prefix(prefix, route_path)
                end = route_matches[index+1].start() if index+1 < len(route_matches) else len(content)
                body = content[er_m.start():end]
                head = re.split(r"\basync\b|=>|\bfunction\b", body, maxsplit=1)[0]
                inline_auth = _AUTH_HINT_RE.findall(head)
                combined_auth = sorted(set(inline_auth + _express_guards_before(content[:er_m.start()], obj_name, route_path)))
                direct_models = sorted(set(_PRISMA_QUERY_RE.findall(body)))
                named_handler = re.search(r",\s*([A-Za-z_$][\w$.]*)\s*\)\s*;", head)
                schemas = sorted(set(re.findall(r"\b(?:validate\(\s*|)(\w+Schema)\b", body)))
                ownership = re.search(r"\b(\w+(?:Id|_id))\s*:\s*req\.user\.(\w+)", body)
                raw_backend_endpoints.append({
                    "method": meth,
                    "path": full_path,
                    "source_file": rel,
                    "framework": "Express",
                    "handler": named_handler[1] if named_handler else f"{rel}:{content.count(chr(10),0,er_m.start())+1}",
                    "direct_models": direct_models,
                    "contract": {"schema_references": schemas,
                                 "request_fields": sorted(set(re.findall(r"req\.(?:body|query|params)\.(\w+)", body))),
                                 "response_statuses": sorted(set(re.findall(r"res\.status\((\d+)\)", body))),
                                 "ownership_filter": ownership[0] if ownership else None},
                    "raw_path": route_path,
                    "prefix_inferred": bool(prefix),
                    "auth_required": bool(combined_auth),
                    "auth_middlewares": combined_auth,
                })

            # Detect axios/api baseURL prefix inside client helper files
            api_base_prefix = "/api" if (
                re.search(r"baseURL\s*:\s*[^,\n]*/api", content)
                or "axios.create" in content
                or "/services/" in f"/{lower_rel}"
                or "/api/" in f"/{lower_rel}"
            ) else ""

            # Frontend HTTP calls with accurate method attribution (NEVER invent POST for GET!)
            for call_m in _FETCH_CALL_RE.finditer(content):
                norm_p = _normalize_client_api_path(call_m.group(1), api_base_prefix)
                if not norm_p:
                    continue
                opts = call_m.group(2) or ""
                m_meth = re.search(r"""method\s*:\s*["'](GET|POST|PUT|PATCH|DELETE)["']""", opts, re.IGNORECASE)
                meth = m_meth.group(1).upper() if m_meth else "GET"
                if (meth, norm_p, rel) not in seen_api_calls:
                    seen_api_calls.add((meth, norm_p, rel))
                    rec = {"method": meth, "path": norm_p, "source_file": rel}
                    frontend_api_calls.append(rec)
                    file_api_calls[rel].append(rec)

            for cli_m in _CLIENT_CALL_RE.finditer(content):
                meth = cli_m.group(2).upper()
                norm_p = _normalize_client_api_path(cli_m.group(3), api_base_prefix or "/api")
                if not norm_p:
                    continue
                if (meth, norm_p, rel) not in seen_api_calls:
                    seen_api_calls.add((meth, norm_p, rel))
                    rec = {"method": meth, "path": norm_p, "source_file": rel}
                    frontend_api_calls.append(rec)
                    file_api_calls[rel].append(rec)

            # React Router / declarative routes
            for r_path, comp, guards in _jsx_routes(content):
                if (r_path, rel) not in seen_routes:
                    seen_routes.add((r_path, rel))
                    routes.append({
                        "path": r_path,
                        "component": comp,
                        "source_file": rel,
                        "source": "static_router",
                        "guard_evidence": guards,
                        "dynamic": ":" in r_path or "*" in r_path,
                    })
            for ro_m in _ROUTER_OBJ_RE.finditer(content):
                r_path = ro_m.group(1).strip()
                comp = (ro_m.group(2) or ro_m.group(3) or "").strip() or None
                if r_path.startswith("/") and (r_path, rel) not in seen_routes:
                    seen_routes.add((r_path, rel))
                    routes.append({
                        "path": r_path,
                        "component": comp,
                        "source_file": rel,
                        "source": "static_router_config",
                        "dynamic": ":" in r_path or "*" in r_path,
                    })

            # Navigation links
            for lnk_m in _LINK_TO_RE.finditer(content):
                to_val = lnk_m.group(1).strip()
                if (to_val, rel) not in seen_nav_links:
                    seen_nav_links.add((to_val, rel))
                    nav_links.append({"target": to_val, "source_file": rel, "kind": "Link"})
            for a_m in _ANCHOR_HREF_RE.finditer(content):
                href_val = a_m.group(1).strip()
                if href_val.startswith("/") and (href_val, rel) not in seen_nav_links:
                    seen_nav_links.add((href_val, rel))
                    nav_links.append({"target": href_val, "source_file": rel, "kind": "a"})

            for tid in _TESTID_LITERAL_RE.findall(content):
                static_testids.add(tid)
            for tpl in _TESTID_TEMPLATE_RE.findall(content):
                dynamic_testid_patterns.add(re.sub(r"\$\{[^}]+\}", "*", tpl))

            comp_matches = _COMPONENT_DECL_RE.findall(content)
            comp_names = [a or b for a, b in comp_matches if (a or b)]
            primary_comp = comp_names[0] if comp_names else (fpath.stem if fpath.stem[:1].isupper() else None)
            is_page = "/pages/" in f"/{lower_rel}" or (primary_comp or "").endswith("Page")
            is_layout = "/layout" in f"/{lower_rel}" or "layout" in (primary_comp or "").lower() or "navbar" in (primary_comp or "").lower()

            comp_testids = sorted(set(_TESTID_LITERAL_RE.findall(content)))
            comp_dyn_testids = sorted({re.sub(r"\$\{[^}]+\}", "*", t) for t in _TESTID_TEMPLATE_RE.findall(content)})

            local_elements: List[Dict[str, Any]] = []
            for btn_m in _BUTTON_RE.finditer(content):
                attrs = _parse_attrs(btn_m.group(1))
                label = _clean_jsx_text(btn_m.group(2)) or attrs.get("aria-label") or attrs.get("title") or ""
                tid = attrs.get("data-testid")
                if not tid and "data-testid" in btn_m.group(1):
                    tpl_m = re.search(r"data-testid\s*=\s*\{`([^`]+)`\}", btn_m.group(1))
                    if tpl_m:
                        tid = re.sub(r"\$\{[^}]+\}", "*", tpl_m.group(1))
                el_rec = {
                    "kind": "button",
                    "label": label,
                    "testid": tid,
                    "component": primary_comp,
                    "source_file": rel,
                    "repeating_component_hint": not is_page and bool(primary_comp and "card" in primary_comp.lower()),
                }
                local_elements.append(el_rec)
                ui_elements.append(el_rec)

            for inp_m in _INPUT_RE.finditer(content):
                tag = inp_m.group(1).lower()
                attrs = _parse_attrs(inp_m.group(2))
                tid = attrs.get("data-testid")
                if not tid and "data-testid" in inp_m.group(2):
                    tpl_m = re.search(r"data-testid\s*=\s*\{`([^`]+)`\}", inp_m.group(2))
                    if tpl_m:
                        tid = re.sub(r"\$\{[^}]+\}", "*", tpl_m.group(1))
                el_rec = {
                    "kind": tag,
                    "input_type": attrs.get("type", "text" if tag == "input" else tag),
                    "name": attrs.get("name"),
                    "id": attrs.get("id"),
                    "placeholder": attrs.get("placeholder"),
                    "aria_label": attrs.get("aria-label"),
                    "testid": tid,
                    "component": primary_comp,
                    "source_file": rel,
                }
                local_elements.append(el_rec)
                ui_elements.append(el_rec)

            has_form = bool(_FORM_RE.search(content))
            if primary_comp or local_elements or comp_testids or has_form:
                role_label = "page" if is_page else ("layout" if is_layout else "component")
                comp_obj = {
                    "component_id": f"comp:{rel}",
                    "name": primary_comp or fpath.stem,
                    "role": role_label,
                    "source_file": rel,
                    "testids": comp_testids,
                    "dynamic_testid_patterns": comp_dyn_testids,
                    "has_form": has_form,
                    "interactive_count": len(local_elements),
                    "control_contracts": _control_contracts(content),
                    "elements": local_elements,
                    "parent_components": [],
                    "child_components": [],
                    "routes": [],
                    "api_callers": list(file_api_calls.get(rel, [])),
                }
                ui_components.append(comp_obj)
                component_by_file[rel] = comp_obj

        lower_content = content.lower()
        if any(tok in lower_content for tok in ("jwt", "jsonwebtoken", "bcrypt", "passlib", "oauth2passwordbearer")):
            auth_signals.append(f"Token/password authentication implementation referenced in {rel}")
        if re.search(r"""/(login|register|signup|auth)""", lower_content):
            auth_signals.append(f"Authentication route/path reference in {rel}")
        if "protectedroute" in lower_content or "requireauth" in lower_content or "get_current_user" in lower_content:
            auth_signals.append(f"Route/endpoint access guard found in {rel}")

    # Build parent <-> child component hierarchy via resolved relative imports
    comp_by_name: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for comp in ui_components:
        comp_by_name[comp["name"]].append(comp)
        for imp_file in file_imports.get(comp["source_file"], []):
            child = component_by_file.get(imp_file)
            if child and child["source_file"] != comp["source_file"]:
                if not any(c["source_file"] == child["source_file"] for c in comp["child_components"]):
                    comp["child_components"].append({
                        "component_id": child["component_id"],
                        "name": child["name"],
                        "source_file": child["source_file"],
                    })
                if not any(p["source_file"] == comp["source_file"] for p in child["parent_components"]):
                    child["parent_components"].append({
                        "component_id": comp["component_id"],
                        "name": comp["name"],
                        "source_file": comp["source_file"],
                    })
            # Also inherit direct API calls made inside an imported service/api helper file
            for sc in file_api_calls.get(imp_file, []):
                if not any(e["path"] == sc["path"] and e["method"] == sc["method"] for e in comp["api_callers"]):
                    comp["api_callers"].append(sc)

    # Propagate routes from router <Route path element={<Page />}> down the component tree
    def _propagate_route(comp_obj: Dict[str, Any], r_path: str, visited: Set[str]) -> None:
        if comp_obj["source_file"] in visited:
            return
        visited.add(comp_obj["source_file"])
        if r_path not in comp_obj["routes"]:
            comp_obj["routes"].append(r_path)
        for ch_ref in comp_obj["child_components"]:
            ch_obj = component_by_file.get(ch_ref["source_file"])
            if ch_obj:
                _propagate_route(ch_obj, r_path, visited)

    for rt in routes:
        comp_name = rt.get("component")
        if comp_name and comp_name in comp_by_name:
            for c_obj in comp_by_name[comp_name]:
                _propagate_route(c_obj, rt["path"], set())

    # Resolve backend route -> related DB models (checking file + 1-hop imported controllers)
    resolved_endpoints: List[Dict[str, Any]] = []
    seen_ep: Set[Tuple[str, str, str]] = set()
    for ep in raw_backend_endpoints:
        path = ep["path"]
        src_file = ep["source_file"]
        stem = Path(src_file).stem.lower()
        if not ep.get("prefix_inferred") and stem in express_mounts and not path.startswith("/api"):
            path = _join_route_prefix(express_mounts[stem], ep.get("raw_path", path))
        key = (ep["method"], path, src_file)
        if key not in seen_ep:
            seen_ep.add(key)
            rel_models: Set[str] = set(file_prisma_models.get(src_file, set())) | set(file_py_models.get(src_file, set()))
            for imp in file_imports.get(src_file, []):
                rel_models |= file_prisma_models.get(imp, set()) | file_py_models.get(imp, set())
            if "direct_models" in ep:
                rel_models = {model_name_lookup.get(m.lower(), m[:1].upper()+m[1:]) for m in ep["direct_models"]}
            resolved_endpoints.append({
                "method": ep["method"],
                "path": path,
                "source_file": src_file,
                "framework": ep["framework"],
                "handler": ep.get("handler"),
                "contract": ep.get("contract", {}),
                "source": "backend_route",
                "auth_required": bool(ep.get("auth_required")),
                "auth_middlewares": ep.get("auth_middlewares") or [],
                "related_db_models": sorted(rel_models),
            })

    # Correlate frontend callers to backend endpoints + add caller-only endpoints accurately by (METHOD, path)
    backend_by_method_path: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for ep in resolved_endpoints:
        norm = re.sub(r":[^/]+|\{[^}]+\}", ":param", ep["path"]).rstrip("/") or "/"
        backend_by_method_path[(ep["method"].upper(), norm.lower())].append(ep)
        ep["frontend_callers"] = []

    for fcall in frontend_api_calls:
        norm = re.sub(r":[^/]+|\{[^}]+\}", ":param", fcall["path"]).rstrip("/") or "/"
        caller_info = {
            "source_file": fcall["source_file"],
            "component": component_by_file[fcall["source_file"]]["name"] if fcall["source_file"] in component_by_file else Path(fcall["source_file"]).stem,
        }
        matched_eps = backend_by_method_path.get((fcall["method"].upper(), norm.lower()), [])
        if matched_eps:
            for ep in matched_eps:
                if caller_info not in ep["frontend_callers"]:
                    ep["frontend_callers"].append(caller_info)
        else:
            key = (fcall["method"], fcall["path"], fcall["source_file"])
            if key not in seen_ep:
                seen_ep.add(key)
                resolved_endpoints.append({
                    "method": fcall["method"],
                    "path": fcall["path"],
                    "source_file": fcall["source_file"],
                    "framework": "Frontend Client",
                    "source": "frontend_client",
                    "auth_required": False,
                    "auth_middlewares": [],
                    "related_db_models": [],
                    "frontend_callers": [caller_info],
                })

    if not routes:
        for fpath in files:
            if fpath.suffix.lower() in (".html", ".htm"):
                rel = fpath.relative_to(project_root).as_posix()
                r_path = "/" if rel.lower() == "index.html" else f"/{rel}"
                routes.append({
                    "path": r_path,
                    "component": fpath.name,
                    "source_file": rel,
                    "source": "static_html",
                    "dynamic": False,
                })

    dedup_deps: List[Dict[str, str]] = []
    seen_dep_keys: Set[Tuple[str, str, str]] = set()
    for dep in dependencies:
        dk = (dep["name"], dep["scope"], dep["source_file"])
        if dk not in seen_dep_keys:
            seen_dep_keys.add(dk)
            dedup_deps.append(dep)

    dedup_models: List[Dict[str, Any]] = []
    seen_models: Set[Tuple[str, str]] = set()
    for m in db_models:
        mk = (m["name"], m["source_file"])
        if mk not in seen_models:
            seen_models.add(mk)
            dedup_models.append(m)

    frameworks = list(frameworks_evidence.keys())
    for fw, refs in frameworks_evidence.items():
        evidence.append(f"Detected {fw} in {', '.join(refs[:3])}")
    if html_titles:
        evidence.append(f"Static HTML <title> value(s): {', '.join(dict.fromkeys(html_titles))}")
    if routes:
        evidence.append(f"Found {len(routes)} static route definition(s) across source files.")
    if resolved_endpoints:
        evidence.append(f"Identified {len(resolved_endpoints)} static API endpoint/client call definition(s).")
    if dedup_models:
        evidence.append(f"Detected {len(dedup_models)} database model(s)/table(s): {', '.join(m['name'] for m in dedup_models[:8])}.")

    if any(r["dynamic"] for r in routes):
        assumptions.append("Dynamic route parameters (e.g. ':id', ':slug') require concrete runtime items to inspect individually.")
    if dynamic_testid_patterns:
        assumptions.append(
            f"Dynamic data-testid template patterns ({', '.join(sorted(dynamic_testid_patterns)[:5])}) expand with runtime record IDs."
        )
    if express_mounts:
        assumptions.append("Express router mount prefixes were derived statically from router import stems and app.use() mounts.")

    redacted_envs = (extraction_meta or {}).get("redacted_env_files") or []
    if redacted_envs:
        limitations.append(
            f"Redacted {len(redacted_envs)} secret .env file(s) ({', '.join(redacted_envs[:4])}); filenames recorded without reading values."
        )
    if (extraction_meta or {}).get("warnings"):
        limitations.extend(extraction_meta["warnings"])
    limitations.append("Vendor and VCS directories (node_modules, .git, venv, dist) were excluded from static analysis.")
    limitations.append("Uploaded source code was analyzed statically and never executed on the host.")

    key_files: List[str] = []
    for rel in rel_paths:
        low = rel.lower()
        if (
            low.endswith(("package.json", "requirements.txt", "pyproject.toml", "schema.prisma", "index.html"))
            or any(ep["path"] == rel for ep in entry_points)
            or "app." in low
            or "router" in low
            or "routes/" in low
        ):
            key_files.append(rel)

    return {
        "security_source": security_source,
        "project_name": chosen_name,
        "description": project_desc,
        "readme_title": readme_title,
        "html_titles": list(dict.fromkeys(html_titles)),
        "root_normalized": project_root != raw_root,
        "package_manager": package_manager,
        "frameworks": frameworks,
        "framework_summary": " + ".join(frameworks[:4]) if frameworks else None,
        "frameworks_evidence": dict(frameworks_evidence),
        "languages": dict(lang_counts.most_common()),
        "module_breakdown": dict(module_counts.most_common()),
        "total_files": len(files),
        "folder_tree": _build_bounded_tree(project_root),
        "key_files": sorted(dict.fromkeys(key_files))[:60],
        "dependencies": dedup_deps[:250],
        "scripts": scripts,
        "entry_points": entry_points[:30],
        "routes": routes[:150],
        "nav_links": nav_links[:100],
        "ui_components": ui_components[:200],
        "ui_elements": ui_elements[:300],
        "static_testids": sorted(static_testids)[:250],
        "dynamic_testid_patterns": sorted(dynamic_testid_patterns)[:100],
        "api_endpoints": resolved_endpoints[:200],
        "db_models": dedup_models[:60],
        "auth_detected": len(auth_signals) > 0,
        "auth_signals": sorted(dict.fromkeys(auth_signals))[:25],
        "environment_files": sorted(dict.fromkeys(env_example_files + list(redacted_envs))),
        "env_var_names": sorted(env_var_names)[:80],
        "testing_frameworks": sorted(testing_frameworks),
        "test_files": sorted(test_files)[:80],
        "evidence": evidence,
        "assumptions": assumptions,
        "limitations": limitations,
    }

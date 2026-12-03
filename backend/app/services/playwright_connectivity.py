"""
Environment-aware target URL resolution and Playwright connectivity verification.

Detects whether Playwright executes natively on the host OS (e.g., Windows) or inside
a Docker container, adapts loopback / host.docker.internal hostnames accordingly,
and verifies target reachability by launching Playwright Chromium before running tests.
"""
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, List, Dict, Any
from urllib.parse import urlparse, urlunparse

import structlog
from app.services.playwright_process import playwright_process

log = structlog.get_logger()

_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


@dataclass
class ConnectivityResult:
    reachable: bool
    original_url: str
    resolved_url: str
    execution_env: str
    final_url: Optional[str] = None
    page_title: Optional[str] = None
    http_status: Optional[int] = None
    error: Optional[str] = None


@dataclass
class DOMInspectionResult:
    inspected: bool
    resolved_url: str
    visited_urls: List[str] = field(default_factory=list)
    testids: List[str] = field(default_factory=list)
    elements: List[Dict[str, Any]] = field(default_factory=list)
    select_controls: List[Dict[str, Any]] = field(default_factory=list)
    dom_summary: str = ""
    error: Optional[str] = None


def is_running_in_docker() -> bool:
    """Return True if the current process is executing inside a Docker container."""
    if os.environ.get("TESTSPHERE_IN_DOCKER", "").strip().lower() in ("1", "true", "yes"):
        return True
    if os.path.exists("/.dockerenv"):
        return True
    try:
        with open("/proc/1/cgroup", "r", encoding="utf-8") as f:
            content = f.read()
            if "docker" in content or "kubepods" in content or "containerd" in content:
                return True
    except OSError:
        pass
    return False


def get_execution_environment() -> str:
    """Return a concise label for the active Playwright execution environment."""
    if is_running_in_docker():
        return "docker"
    return platform.system().lower() or "host"


def _can_resolve_host(hostname: str) -> bool:
    try:
        socket.getaddrinfo(hostname, None)
        return True
    except OSError:
        return False


def resolve_execution_url(url: str, in_docker: Optional[bool] = None) -> str:
    """
    Adapt a project target URL for the active Playwright execution environment.

    - Inside Docker: translates localhost / 127.0.0.1 / ::1 -> host.docker.internal
    - On Host (e.g. Windows): keeps localhost as localhost; if host.docker.internal
      was configured by the user but does not resolve on host, falls back to localhost.
    """
    if not url:
        return url

    parsed = urlparse(url.strip())
    if not parsed.scheme or not parsed.hostname:
        return url.strip()

    docker_mode = is_running_in_docker() if in_docker is None else in_docker
    host = parsed.hostname.lower()
    new_host = None

    if docker_mode:
        if host in _LOOPBACK_HOSTS:
            new_host = "host.docker.internal"
    else:
        if host == "host.docker.internal" and not _can_resolve_host("host.docker.internal"):
            new_host = "localhost"

    if not new_host:
        return url.strip()

    # Rebuild netloc preserving userinfo (if any) and port
    netloc = new_host
    if parsed.port:
        netloc = f"{new_host}:{parsed.port}"
    if parsed.username:
        auth = parsed.username
        if parsed.password:
            auth = f"{auth}:{parsed.password}"
        netloc = f"{auth}@{netloc}"

    return urlunparse(parsed._replace(netloc=netloc))


def resolve_playwright_runner() -> tuple[str, str, str]:
    """
    Locate Node.js executable, @playwright/test CLI script, and node_modules directory.
    Returns (node_exe, cli_path, node_modules_dir).
    """
    node_exe = shutil.which("node")
    if not node_exe:
        raise RuntimeError(
            "Node.js executable was not found in system PATH. "
            "Please ensure Node.js (v18+) is installed and accessible."
        )

    current_file = Path(__file__).resolve()
    backend_root = current_file.parent.parent.parent  # app/services/... -> backend
    repo_root = backend_root.parent

    candidate_roots = [
        backend_root / "node_modules",
        repo_root / "node_modules",
        repo_root / "frontend" / "node_modules",
    ]

    env_node_path = os.environ.get("NODE_PATH")
    if env_node_path:
        for p in env_node_path.split(os.pathsep):
            if p.strip():
                candidate_roots.append(Path(p.strip()))

    for cand in candidate_roots:
        cli_cand = cand / "@playwright" / "test" / "cli.js"
        if cli_cand.exists() and cli_cand.is_file():
            return (node_exe, str(cli_cand), str(cand))

    raise RuntimeError(
        "Playwright test runner dependency '@playwright/test' was not found. "
        "Please run 'npm install' in the backend directory."
    )


def _run_node_playwright_script(
    script_builder,
    timeout_s: int = 25,
) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Execute a temporary Playwright Node.js script and parse its trailing JSON stdout line."""
    node_exe, _, node_modules_dir = resolve_playwright_runner()
    tmp_dir = tempfile.mkdtemp(prefix="ts_probe_")
    try:
        probe_script = os.path.join(tmp_dir, "probe.js")
        pw_pkg = os.path.join(node_modules_dir, "playwright").replace("\\", "/")
        pw_test_pkg = os.path.join(node_modules_dir, "@playwright", "test").replace("\\", "/")
        with open(probe_script, "w", encoding="utf-8") as f:
            f.write(script_builder(pw_pkg, pw_test_pkg))

        proc_env = {
            **os.environ,
            "NODE_PATH": node_modules_dir,
        }
        custom_browser_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
        if custom_browser_path and custom_browser_path != "0":
            proc_env["PLAYWRIGHT_BROWSERS_PATH"] = custom_browser_path
        elif "PLAYWRIGHT_BROWSERS_PATH" in proc_env and proc_env["PLAYWRIGHT_BROWSERS_PATH"] == "0":
            del proc_env["PLAYWRIGHT_BROWSERS_PATH"]

        with playwright_process(
            [node_exe, probe_script], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", cwd=tmp_dir, env=proc_env,
        ) as proc:
            stdout, stderr = proc.communicate(timeout=timeout_s)

        stdout_lines = [line.strip() for line in stdout.splitlines() if line.strip()]
        for line in reversed(stdout_lines):
            if line.startswith("{") and line.endswith("}"):
                try:
                    return json.loads(line), None
                except json.JSONDecodeError:
                    pass

        raw_err = (stderr or stdout or f"Probe exited with code {proc.returncode}").strip()
        return None, raw_err
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def check_target_reachable_via_playwright(
    target_url: str,
    browser_name: str = "chromium",
    timeout_ms: int = 15000,
) -> ConnectivityResult:
    """
    Launch Playwright browser in the actual execution environment and attempt to open
    the resolved target URL before starting a test run.
    """
    exec_env = get_execution_environment()
    resolved_url = resolve_execution_url(target_url)

    try:
        def _build_script(pw_pkg: str, pw_test_pkg: str) -> str:
            return f"""
let pw;
try {{
  pw = require({json.dumps(pw_pkg)});
}} catch (e) {{
  pw = require({json.dumps(pw_test_pkg)});
}}

(async () => {{
  const browserTypeName = {json.dumps((browser_name or 'chromium').lower())};
  const browserType = pw[browserTypeName] || pw.chromium;
  let browser;
  try {{
    browser = await browserType.launch({{ headless: true }});
    const context = await browser.newContext();
    const page = await context.newPage();
    const response = await page.goto({json.dumps(resolved_url)}, {{
      waitUntil: 'domcontentloaded',
      timeout: {int(timeout_ms)},
    }});
    const title = await page.title().catch(() => '');
    const status = response ? response.status() : null;
    const finalUrl = page.url();
    if (status !== null && status >= 500) {{
      console.log(JSON.stringify({{
        reachable: false,
        http_status: status,
        final_url: finalUrl,
        page_title: title,
        error: `Target returned HTTP ${{status}}`,
      }}));
      process.exitCode = 1;
    }} else {{
      console.log(JSON.stringify({{
        reachable: true,
        http_status: status,
        final_url: finalUrl,
        page_title: title,
      }}));
    }}
  }} catch (err) {{
    console.log(JSON.stringify({{
      reachable: false,
      error: err && err.message ? err.message : String(err),
    }}));
    process.exitCode = 1;
  }} finally {{
    if (browser) await browser.close().catch(() => {{}});
  }}
}})();
"""

        payload, raw_err = _run_node_playwright_script(
            _build_script,
            timeout_s=max(20, int(timeout_ms / 1000) + 10),
        )

        if payload is not None:
            err_msg = payload.get("error")
            if not payload.get("reachable") and err_msg:
                hint = ""
                if exec_env == "docker" and "host.docker.internal" in resolved_url:
                    hint = " Ensure the target dev server on the Windows host binds to 0.0.0.0 and allows host.docker.internal."
                err_msg = f"Target application '{resolved_url}' is unreachable from Playwright ({exec_env}): {err_msg}.{hint}".strip()
            return ConnectivityResult(
                reachable=bool(payload.get("reachable")),
                original_url=target_url,
                resolved_url=resolved_url,
                execution_env=exec_env,
                final_url=payload.get("final_url"),
                page_title=payload.get("page_title"),
                http_status=payload.get("http_status"),
                error=err_msg,
            )

        return ConnectivityResult(
            reachable=False,
            original_url=target_url,
            resolved_url=resolved_url,
            execution_env=exec_env,
            error=f"Playwright connectivity probe failed ({exec_env}): {raw_err}",
        )
    except RuntimeError as exc:
        return ConnectivityResult(
            reachable=False,
            original_url=target_url,
            resolved_url=resolved_url,
            execution_env=exec_env,
            error=str(exc),
        )
    except subprocess.TimeoutExpired:
        return ConnectivityResult(
            reachable=False,
            original_url=target_url,
            resolved_url=resolved_url,
            execution_env=exec_env,
            error=f"Timed out trying to reach '{resolved_url}' from Playwright ({exec_env}).",
        )


def _format_dom_summary(
    visited_urls: List[str],
    testids: List[str],
    elements: List[Dict[str, Any]],
    select_controls: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Render a compact, high-signal inventory of verified DOM selectors and <select> options for prompt grounding."""
    lines = [
        f"LIVE TARGET DOM INVENTORY (inspected routes: {', '.join(visited_urls)})",
        "Use ONLY verified selectors listed below or grounded accessible role/label/placeholder/id/href selectors. NEVER invent unverified data-testid attributes.",
    ]
    if testids:
        lines.append(f"Verified data-testid values ({len(testids)}): {', '.join(testids[:100])}")
    if select_controls:
        lines.append(
            "FORM <select> CONTROLS (always inspected regardless of page size — for action_type='select', use exact enabled option 'value', NOT human label):"
        )
        for sc in select_controls:
            route = sc.get("route") or "/"
            sel = sc.get("selector") or "select"
            lbl = sc.get("label") or ""
            disabled_flag = " [SELECT DISABLED]" if sc.get("disabled") else ""
            opt_parts = []
            for opt in (sc.get("options") or [])[:25]:
                val = opt.get("value", "")
                olab = opt.get("label", "")
                flags = []
                if opt.get("selected"):
                    flags.append("selected")
                if opt.get("disabled"):
                    flags.append("DISABLED")
                flag_str = f" [{','.join(flags)}]" if flags else ""
                opt_parts.append(f"{{value={json.dumps(val)}, label={json.dumps(olab)}{flag_str}}}")
            lbl_str = f" (label={json.dumps(lbl)})" if lbl else ""
            lines.append(f"- Route {route}: {sel}{lbl_str}{disabled_flag}: options=[{', '.join(opt_parts)}]")
    if elements:
        lines.append("Interactive & key DOM elements (grouped by route):")
        by_route: Dict[str, List[str]] = {}
        for el in elements[:160]:
            route = el.get("route") or "/"
            sel = el.get("selector") or ""
            role = el.get("role") or el.get("tag") or "el"
            label = (el.get("label") or "").strip()[:60]
            cnt = el.get("count", 1)
            opts = el.get("options") or []
            details = []
            if role:
                details.append(role)
            if label:
                details.append(label)
            if cnt and cnt > 1:
                details.append(f"matches={cnt} -> use '{sel} >> nth=0'")
            if opts:
                details.append(f"options={opts}")
            entry = f"{sel} ({'; '.join(details)})" if details else sel
            by_route.setdefault(route, []).append(entry)
        for route, entries in by_route.items():
            lines.append(f"- Route {route}: " + "; ".join(entries[:45]))
    summary = "\n".join(lines)
    return summary[:9000]


def inspect_target_dom(
    target_url: str,
    browser_name: str = "chromium",
    timeout_ms: int = 12000,
    max_nav_routes: int = 4,
) -> DOMInspectionResult:
    """
    Generically inspect the live rendered DOM of target_url (and top same-origin nav links)
    using Playwright so test generation uses real selectors present in the application.
    """
    resolved_url = resolve_execution_url(target_url)
    if not resolved_url:
        return DOMInspectionResult(inspected=False, resolved_url="", error="Empty target_url")

    try:
        def _build_script(pw_pkg: str, pw_test_pkg: str) -> str:
            return f"""
let pw;
try {{
  pw = require({json.dumps(pw_pkg)});
}} catch (e) {{
  pw = require({json.dumps(pw_test_pkg)});
}}

async function collectDomFromPage(page, baseOrigin) {{
  return await page.evaluate((origin) => {{
    const escapeAttr = (v) => String(v || '').replace(/\\\\/g, '\\\\\\\\').replace(/'/g, "\\\\'");
    const isVisible = (el) => {{
      const style = window.getComputedStyle(el);
      return style && style.display !== 'none' && style.visibility !== 'hidden';
    }};
    const testids = new Set();
    const elements = [];
    const seenSel = new Set();
    const navUrls = [];
    const seenUrls = new Set([window.location.href]);

    document.querySelectorAll('[data-testid]').forEach((el) => {{
      const tid = (el.getAttribute('data-testid') || '').trim();
      if (tid) testids.add(tid);
    }});

    document.querySelectorAll('nav a[href], header a[href]').forEach((a) => {{
      try {{
        const u = new URL(a.getAttribute('href'), window.location.origin);
        if (u.origin === origin && !seenUrls.has(u.href) && !u.pathname.includes('logout')) {{
          seenUrls.add(u.href);
          navUrls.push(u.href);
        }}
      }} catch (_) {{}}
    }});

    const inferRole = (el) => {{
      const explicit = el.getAttribute('role');
      if (explicit) return explicit;
      const tag = el.tagName.toLowerCase();
      if (tag === 'a' && el.getAttribute('href')) return 'link';
      if (tag === 'button') return 'button';
      if (tag === 'select') return 'combobox';
      if (tag === 'textarea') return 'textbox';
      if (tag === 'input') {{
        const t = (el.getAttribute('type') || 'text').toLowerCase();
        if (t === 'checkbox') return 'checkbox';
        if (t === 'radio') return 'radio';
        if (t === 'submit' || t === 'button') return 'button';
        if (t === 'search') return 'searchbox';
        return 'textbox';
      }}
      if (/^h[1-6]$/.test(tag)) return 'heading';
      return tag;
    }};

    const inferLabel = (el) => {{
      const aria = (el.getAttribute('aria-label') || '').trim();
      if (aria) return aria;
      const ph = (el.getAttribute('placeholder') || '').trim();
      if (ph) return ph;
      if (el.id) {{
        const lbl = document.querySelector(`label[for="${{CSS.escape(el.id)}}"]`);
        if (lbl && lbl.innerText.trim()) return lbl.innerText.trim();
      }}
      const txt = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
      return txt.slice(0, 60);
    }};

    const candidates = document.querySelectorAll(
      '[data-testid], a[href], button, input, select, textarea, [role="button"], [role="link"]'
    );
    for (const el of candidates) {{
      if (elements.length >= 60) break;
      if (!isVisible(el)) continue;
      const tid = (el.getAttribute('data-testid') || '').trim();
      const role = inferRole(el);
      const label = inferLabel(el);
      const ph = (el.getAttribute('placeholder') || '').trim();
      const href = el.getAttribute('href') || '';
      let selector = '';
      if (tid) {{
        selector = `[data-testid='${{escapeAttr(tid)}}']`;
      }} else if (role && label && ['button', 'link', 'combobox', 'checkbox', 'searchbox', 'textbox'].includes(role)) {{
        const safeName = label.replace(/"/g, '\\\\"');
        selector = `role=${{role}}[name="${{safeName}}"]`;
      }} else if (ph) {{
        selector = `[placeholder='${{escapeAttr(ph)}}']`;
      }} else if (el.id) {{
        selector = `#${{el.id}}`;
      }} else if (el.tagName.toLowerCase() === 'a' && href) {{
        selector = `a[href='${{escapeAttr(href)}}']`;
      }}
      if (!selector || seenSel.has(selector)) continue;
      seenSel.add(selector);
      const tidCount = tid ? document.querySelectorAll(`[data-testid='${{escapeAttr(tid)}}']`).length : 1;
      const options = el.tagName.toLowerCase() === 'select'
        ? Array.from(el.options || []).slice(0, 8).map((o) => o.value).filter(Boolean)
        : [];
      elements.push({{
        route: window.location.pathname || '/',
        selector,
        tag: el.tagName.toLowerCase(),
        role,
        label,
        testid: tid || null,
        count: tidCount,
        options,
      }});
    }}
    // Dedicated pass over EVERY visible <select> control independent of general element limit
    const selectControls = [];
    const seenSelects = new Set();
    for (const selEl of document.querySelectorAll('select')) {{
      if (!isVisible(selEl)) continue;
      const tid = (selEl.getAttribute('data-testid') || '').trim();
      const label = inferLabel(selEl);
      const selName = (selEl.getAttribute('name') || '').trim();
      let selSelector = '';
      if (tid) {{
        selSelector = `[data-testid='${{escapeAttr(tid)}}']`;
      }} else if (selEl.id) {{
        selSelector = `#${{selEl.id}}`;
      }} else if (label) {{
        const safeName = label.replace(/"/g, '\\\\"');
        selSelector = `role=combobox[name="${{safeName}}"]`;
      }} else if (selName) {{
        selSelector = `select[name='${{escapeAttr(selName)}}']`;
      }} else {{
        selSelector = 'select';
      }}
      if (seenSelects.has(selSelector)) continue;
      seenSelects.add(selSelector);
      const opts = Array.from(selEl.options || []).map((o) => ({{
        value: o.value,
        label: (o.textContent || '').replace(/\\s+/g, ' ').trim(),
        selected: Boolean(o.selected),
        disabled: Boolean(o.disabled),
      }}));
      selectControls.push({{
        route: window.location.pathname || '/',
        selector: selSelector,
        label: label || null,
        disabled: Boolean(selEl.disabled),
        options: opts,
      }});
    }}

    return {{
      route: window.location.pathname || '/',
      testids: Array.from(testids),
      elements,
      selectControls,
      navUrls,
    }};
  }}, baseOrigin);
}}

async function waitForPageAndSelects(page) {{
  await page.waitForLoadState('networkidle', {{ timeout: 2500 }}).catch(() => {{}});
  await page.waitForFunction(() => {{
    const selects = Array.from(document.querySelectorAll('select'));
    if (selects.length === 0) return true;
    return selects.every((s) => s.options && s.options.length > 0);
  }}, {{ timeout: 1500 }}).catch(() => {{}});
  await page.waitForTimeout(250);
}}

(async () => {{
  const browserTypeName = {json.dumps((browser_name or 'chromium').lower())};
  const browserType = pw[browserTypeName] || pw.chromium;
  let browser;
  try {{
    browser = await browserType.launch({{ headless: true }});
    const context = await browser.newContext();
    const page = await context.newPage();
    const startUrl = {json.dumps(resolved_url)};
    const origin = new URL(startUrl).origin;
    await page.goto(startUrl, {{ waitUntil: 'domcontentloaded', timeout: {int(timeout_ms)} }});
    await waitForPageAndSelects(page);

    const visited = [page.url()];
    const allTestids = new Set();
    const allElements = [];
    const allSelects = [];
    const first = await collectDomFromPage(page, origin);
    first.testids.forEach((t) => allTestids.add(t));
    allElements.push(...first.elements);
    allSelects.push(...(first.selectControls || []));

    const extraUrls = (first.navUrls || []).slice(0, {int(max_nav_routes)});
    for (const nextUrl of extraUrls) {{
      try {{
        await page.goto(nextUrl, {{ waitUntil: 'domcontentloaded', timeout: 6000 }});
        await waitForPageAndSelects(page);
        visited.push(page.url());
        const sub = await collectDomFromPage(page, origin);
        sub.testids.forEach((t) => allTestids.add(t));
        allElements.push(...sub.elements);
        allSelects.push(...(sub.selectControls || []));
      }} catch (_) {{}}
    }}

    console.log(JSON.stringify({{
      inspected: true,
      visited_urls: visited,
      testids: Array.from(allTestids),
      elements: allElements,
      select_controls: allSelects,
    }}));
  }} catch (err) {{
    console.log(JSON.stringify({{
      inspected: false,
      error: err && err.message ? err.message : String(err),
    }}));
  }} finally {{
    if (browser) await browser.close().catch(() => {{}});
  }}
}})();
"""

        payload, raw_err = _run_node_playwright_script(_build_script, timeout_s=28)
        if not payload or not payload.get("inspected"):
            return DOMInspectionResult(
                inspected=False,
                resolved_url=resolved_url,
                error=(payload or {}).get("error") or raw_err or "DOM inspection returned no data",
            )

        visited_urls = payload.get("visited_urls") or [resolved_url]
        testids = payload.get("testids") or []
        elements = payload.get("elements") or []
        select_controls = payload.get("select_controls") or []
        return DOMInspectionResult(
            inspected=True,
            resolved_url=resolved_url,
            visited_urls=visited_urls,
            testids=testids,
            elements=elements,
            select_controls=select_controls,
            dom_summary=_format_dom_summary(visited_urls, testids, elements, select_controls),
        )
    except Exception as exc:
        log.warning("playwright.dom_inspection_skipped", target_url=resolved_url, error=str(exc))
        return DOMInspectionResult(inspected=False, resolved_url=resolved_url, error=str(exc))


def verify_selectors_against_dom(
    dom_result: DOMInspectionResult,
    selectors: List[str],
    select_steps: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Deterministically check generated selectors and `<select>` option values against
    inspected DOM elements/select_controls without making extra AI calls or weakening assertions.
    """
    if not dom_result or not dom_result.inspected:
        return {"verified": False, "reason": "DOM inspection unavailable"}

    known_testids = set(dom_result.testids or [])
    known_selectors = {el.get("selector") for el in (dom_result.elements or []) if el.get("selector")}
    select_by_selector: Dict[str, Dict[str, Any]] = {}
    for sc in (dom_result.select_controls or []):
        if sc.get("selector"):
            known_selectors.add(sc["selector"])
            select_by_selector[sc["selector"]] = sc

    matched: List[str] = []
    unmatched_testids: List[str] = []

    tid_pattern = re.compile(r"""\[data-testid=['"]([^'"]+)['"]\]""")
    for sel in selectors:
        if not sel or not isinstance(sel, str):
            continue
        clean = sel.strip()
        if clean in known_selectors:
            matched.append(clean)
            continue
        m = tid_pattern.search(clean)
        if m:
            tid_val = m.group(1)
            if tid_val in known_testids:
                matched.append(clean)
            else:
                unmatched_testids.append(clean)

    matched_select_options: List[Dict[str, Any]] = []
    missing_select_options: List[Dict[str, Any]] = []
    for st in (select_steps or []):
        sel = (st.get("selector") or "").strip()
        val = st.get("value")
        order = st.get("order")
        if not sel:
            continue
        sc = select_by_selector.get(sel)
        if not sc:
            # Try matching by data-testid attribute substring
            m = tid_pattern.search(sel)
            if m:
                tid_key = f"[data-testid='{m.group(1)}']"
                sc = select_by_selector.get(tid_key)
        if not sc:
            continue
        opts = sc.get("options") or []
        exact_val = next((o for o in opts if o.get("value") == val), None)
        if exact_val:
            if exact_val.get("disabled"):
                missing_select_options.append({
                    "order": order,
                    "selector": sel,
                    "value": val,
                    "reason": "option_disabled",
                    "available_values": [o.get("value") for o in opts if not o.get("disabled")],
                })
            else:
                matched_select_options.append({"order": order, "selector": sel, "value": val})
        else:
            label_match = next((o for o in opts if o.get("label") == val), None)
            missing_select_options.append({
                "order": order,
                "selector": sel,
                "value": val,
                "reason": "used_label_instead_of_value" if label_match else "option_not_found",
                "suggested_value": label_match.get("value") if label_match else None,
                "available_values": [o.get("value") for o in opts if not o.get("disabled")],
            })

    return {
        "verified": True,
        "visited_urls": dom_result.visited_urls,
        "matched_count": len(matched),
        "unmatched_testid_selectors": sorted(set(unmatched_testids)),
        "select_controls_count": len(dom_result.select_controls or []),
        "matched_select_options": matched_select_options,
        "missing_select_options": missing_select_options,
    }

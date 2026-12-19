"""
Local read-only Playwright live application explorer (Stages 1 & 2).

Safely explores accessible application routes one by one using strictly read-only
GET navigation (`page.goto`). Never submits checkout/purchase forms, deletes data,
clicks destructive actions, or triggers mutating API calls.
Captures per-route accessibility statuses, visible sections, forms, interactive UI
elements, <select> options, global + scoped selector uniqueness & match counts,
parent/record context, per-page API traffic (with exact HTTP methods), and runtime errors.
"""
import asyncio
import json
from typing import Any, Dict, List, Optional

import structlog

from app.services.playwright_connectivity import (
    _run_node_playwright_script,
    get_execution_environment,
    resolve_execution_url,
)

log = structlog.get_logger()

_MAX_PAGES_TO_EXPLORE = 20


def _build_explorer_script(
    entry_url: str,
    candidate_paths: List[str],
    max_pages: int,
    timeout_ms: int,
) -> Any:
    def _builder(pw_pkg: str, pw_test_pkg: str) -> str:
        from pathlib import Path
        observer = (Path(__file__).resolve().parents[1] / 'security' / 'observation.js').read_text(encoding='utf-8')
        return f"""
{observer}
let pw;
try {{
  pw = require({json.dumps(pw_pkg)});
}} catch (e) {{
  pw = require({json.dumps(pw_test_pkg)});
}}

const ENTRY_URL = {json.dumps(entry_url)};
const CANDIDATE_PATHS = {json.dumps(candidate_paths)};
const MAX_PAGES = {int(max_pages)};
const NAV_TIMEOUT_MS = {int(timeout_ms)};

function normalizePathKey(urlStr) {{
  try {{
    const u = new URL(urlStr);
    let p = u.pathname || '/';
    if (p.length > 1 && p.endsWith('/')) p = p.slice(0, -1);
    return p;
  }} catch {{
    return urlStr;
  }}
}}

function pathPrefixPattern(pathname) {{
  const parts = (pathname || '/').split('/').filter(Boolean);
  for (const pattern of CANDIDATE_PATHS) {{
    if (!pattern.includes(':')) continue;
    const segments = pattern.split('/').filter(Boolean);
    if (segments.length === parts.length && segments.every((s,i) => s.startsWith(':') || s === parts[i])) return pattern;
  }}
  return pathname;
}}

function isSafeStaticCandidate(path) {{
  if (!path || typeof path !== 'string') return false;
  if (!path.startsWith('/') || path.startsWith('//')) return false;
  if (path.includes(':') || path.includes('*')) return false;
  const low = path.toLowerCase();
  if (low.includes('logout') || low.includes('signout') || low.includes('delete')) return false;
  return true;
}}

(async () => {{
  const entryOrigin = new URL(ENTRY_URL).origin;
  const queue = [ENTRY_URL];
  const queuedKeys = new Set([normalizePathKey(ENTRY_URL)]);

  // Seed prioritized static routes first (non-parameterized)
  for (const cp of CANDIDATE_PATHS) {{
    if (isSafeStaticCandidate(cp)) {{
      try {{
        const target = new URL(cp, entryOrigin).toString();
        const k = normalizePathKey(target);
        if (!queuedKeys.has(k)) {{
          queuedKeys.add(k);
          queue.push(target);
        }}
      }} catch {{}}
    }}
  }}

  let browser;
  const pagesReport = [];
  const discoveredLinks = new Set();
  const observedApiRequests = [];
  const seenApiKeys = new Set();
  const seenDynamicSamples = new Set();
  const limitations = [];
  let entryReachable = false;
  let entryError = null;
  let entryStatus = null;
  let blockedMutations = 0;

  try {{
    browser = await pw.chromium.launch({{ headless: true }});
    const context = await browser.newContext({{ serviceWorkers: 'block', viewport: {{ width: 1280, height: 720 }} }});

    await context.route('**/*', route => {{
      if (!['GET', 'HEAD', 'OPTIONS'].includes(route.request().method())) {{
        blockedMutations++;
        return route.abort();
      }}
      return route.continue();
    }});
    const page = await context.newPage();

    let activeRoute = '/';
    let currentRouteApiList = [];
    let currentRouteSeenApi = new Set();

    page.on('response', (res) => {{
      try {{
        const req = res.request();
        const rt = req.resourceType();
        if (rt === 'fetch' || rt === 'xhr') {{
          const u = new URL(req.url());
          const method = req.method().toUpperCase();
          const pathWithQuery = u.pathname + (u.search || '');
          const globalKey = `${{method}} ${{pathWithQuery}}`;
          const routeKey = `${{method}} ${{u.pathname}}`;

          if (!currentRouteSeenApi.has(routeKey)) {{
            currentRouteSeenApi.add(routeKey);
            currentRouteApiList.push({{
              same_origin: u.origin === entryOrigin, method,
              path: pathWithQuery,
              pathname: u.pathname,
              status: res.status(),
              resource_type: rt,
              triggered_on: activeRoute,
            }});
          }}

          if (!seenApiKeys.has(globalKey)) {{
            seenApiKeys.add(globalKey);
            observedApiRequests.push({{
              method,
              path: pathWithQuery,
              pathname: u.pathname,
              url: req.url(),
              status: res.status(),
              resource_type: rt,
              triggered_on: activeRoute,
            }});
          }}
        }}
      }} catch {{}}
    }});

    const visitedKeys = new Set();

    for (let idx = 0; idx < queue.length && pagesReport.length < MAX_PAGES; idx++) {{
      const targetUrl = queue[idx];
      const reqKey = normalizePathKey(targetUrl);
      if (visitedKeys.has(reqKey)) continue;
      visitedKeys.add(reqKey);

      activeRoute = reqKey;
      currentRouteApiList = [];
      currentRouteSeenApi = new Set();

      const t0 = Date.now();
      let response = null;
      let navError = null;
      const consoleErrors = [];
      const pageErrors = [];

      const consoleHandler = (msg) => {{
        if (msg.type() === 'error') {{
          consoleErrors.push(msg.text().slice(0, 200));
        }}
      }};
      const pageErrHandler = (err) => {{
        pageErrors.push((err && err.message ? err.message : String(err)).slice(0, 200));
      }};
      page.on('console', consoleHandler);
      page.on('pageerror', pageErrHandler);

      try {{
        response = await page.goto(targetUrl, {{
          waitUntil: 'domcontentloaded',
          timeout: NAV_TIMEOUT_MS,
        }});
        await page.waitForLoadState('networkidle', {{ timeout: 1800 }}).catch(() => {{}});
        await page.waitForTimeout(250);
      }} catch (err) {{
        navError = err && err.message ? err.message : String(err);
      }} finally {{
        page.off('console', consoleHandler);
        page.off('pageerror', pageErrHandler);
      }}

      const status = response ? response.status() : null;
      const finalUrl = page.url();
      const loadMs = Date.now() - t0;

      if (idx === 0) {{
        entryStatus = status;
        if (navError) {{
          entryReachable = false;
          entryError = navError;
          break;
        }}
        if (status !== null && status >= 500) {{
          entryReachable = false;
          entryError = `Application returned HTTP ${{status}} at ${{targetUrl}}`;
          break;
        }}
        entryReachable = true;
      }} else if (navError) {{
        const errLine = navError.split('\\n')[0];
        limitations.push(`Route ${{reqKey}} failed to load: ${{errLine}}`);
        pagesReport.push({{
          requested_route: reqKey,
          final_route: reqKey,
          url: targetUrl,
          http_status: status,
          load_time_ms: loadMs,
          accessibility_status: 'failed',
          title: '',
          meta_description: '',
          headings: [],
          body_text_length: 0,
          redirected: false,
          auth_restricted: false,
          sections: [],
          forms: [],
          landmarks: {{}},
          elements: [],
          page_api_calls: currentRouteApiList,
          console_errors: [errLine, ...consoleErrors],
        }});
        continue;
      }}

      const finalKey = normalizePathKey(finalUrl);
      const redirected = finalKey !== reqKey;

      const snapshot = await page.evaluate(() => {{
        const title = document.title || '';
        const metaDesc = (document.querySelector('meta[name="description"]') || {{}}).content || '';
        const h1Texts = Array.from(document.querySelectorAll('h1, h2')).slice(0, 10)
          .map(el => (el.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 120))
          .filter(Boolean);

        const bodyText = ((document.body && document.body.innerText) || '').trim();
        const bodyTextLen = bodyText.length;
        const bodyLow = bodyText.slice(0, 900).toLowerCase();

        const internalHrefs = [];
        document.querySelectorAll('a[href]').forEach((a) => {{
          const rawHref = a.getAttribute('href') || '';
          if (!rawHref || rawHref.startsWith('#') || rawHref.startsWith('mailto:') || rawHref.startsWith('tel:')) return;
          try {{
            const resolved = new URL(rawHref, window.location.href);
            if (resolved.origin === window.location.origin) {{
              internalHrefs.push({{
                href: resolved.pathname + (resolved.search || ''),
                pathname: resolved.pathname,
                fullUrl: resolved.toString(),
                text: (a.innerText || a.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ').slice(0, 80),
              }});
            }}
          }} catch {{}}
        }});

        function isVisible(el) {{
          if (!el) return false;
          const style = window.getComputedStyle(el);
          if (!style || style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
          const rect = el.getBoundingClientRect();
          return rect.width > 0 && rect.height > 0;
        }}

        function cssEscapeIdent(s) {{
          return s.replace(/["\\\\]/g, '\\\\$&');
        }}

        function findLabel(el) {{
          const aria = el.getAttribute('aria-label');
          if (aria) return aria.trim();
          if (el.id) {{
            try {{
              const lbl = document.querySelector(`label[for="${{cssEscapeIdent(el.id)}}"]`);
              if (lbl && lbl.innerText) return lbl.innerText.trim().replace(/\\s+/g, ' ').slice(0, 100);
            }} catch {{}}
          }}
          const wrapLbl = el.closest('label');
          if (wrapLbl && wrapLbl.innerText) return wrapLbl.innerText.trim().replace(/\\s+/g, ' ').slice(0, 100);
          return '';
        }}

        function countMatches(selector) {{
          try {{
            return document.querySelectorAll(selector).length;
          }} catch {{
            return -1;
          }}
        }}

        function findParentContext(el) {{
          let cur = el.parentElement;
          let depth = 0;
          while (cur && depth < 7) {{
            const tid = cur.getAttribute('data-testid');
            const tag = cur.tagName.toLowerCase();
            const cls = typeof cur.className === 'string' ? cur.className : '';
            const isSemanticParent = Boolean(
              tid || cur.id ||
              ['article', 'form', 'nav', 'header', 'footer', 'aside', 'dialog', 'section', 'tr', 'li', 'table'].includes(tag) ||
              /(card|item|modal|drawer|panel|toolbar|sidebar|filters?|checkout|cart|product)/i.test(cls)
            );
            if (isSemanticParent) {{
              const heading = cur.querySelector('h1, h2, h3, h4, strong');
              const headingText = heading ? (heading.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 80) : '';
              const itemLink = cur.querySelector('a[href*="/products/"], a[href*="/category/"], a[href*="/orders/"]');
              const itemHref = itemLink ? itemLink.getAttribute('href') : null;
              const surrounding = (cur.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 120);
              let parentSelector = tid
                ? `[data-testid="${{cssEscapeIdent(tid)}}"]`
                : (cur.id ? `#${{cssEscapeIdent(cur.id)}}` : null);
              if (!parentSelector && itemHref && itemHref.length < 100) {{
                // Check if ancestor contains a unique href anchor (card pattern without outer testid)
                const hrefSel = `${{tag}}:has(a[href="${{cssEscapeIdent(itemHref)}}"])`;
                if (countMatches(hrefSel) === 1) {{
                  parentSelector = hrefSel;
                }}
              }}
              if (!parentSelector) parentSelector = tag;
              const parentMatchCount = countMatches(parentSelector);
              return {{
                parent_tag: tag,
                parent_testid: tid || null,
                parent_id: cur.id || null,
                parent_selector: parentSelector,
                parent_match_count: parentMatchCount,
                parent_heading: headingText || null,
                item_href: itemHref,
                surrounding_text: surrounding || null,
              }};
            }}
            cur = cur.parentElement;
            depth++;
          }}
          return null;
        }}

        const interactive = [];
        const selectorNodes = Array.from(document.querySelectorAll(
          'button, a[href], input, select, textarea, [role="button"], [role="link"], [role="textbox"], [data-testid]'
        ));
        const seenNodes = new Set();

        for (const el of selectorNodes) {{
          if (seenNodes.has(el)) continue;
          seenNodes.add(el);
          if (interactive.length >= 130) break;

          const tag = el.tagName.toLowerCase();
          const role = el.getAttribute('role') || (
            tag === 'button' ? 'button' :
            tag === 'a' ? 'link' :
            tag === 'select' ? 'combobox' :
            tag === 'textarea' ? 'textbox' :
            tag === 'input' ? (
              ['checkbox'].includes((el.type || '').toLowerCase()) ? 'checkbox' :
              ['radio'].includes((el.type || '').toLowerCase()) ? 'radio' :
              ['submit', 'button', 'reset'].includes((el.type || '').toLowerCase()) ? 'button' : 'textbox'
            ) : ''
          );
          const tid = el.getAttribute('data-testid') || '';
          const id = el.id || '';
          const nameAttr = el.getAttribute('name') || '';
          const placeholder = el.getAttribute('placeholder') || '';
          const ariaLabel = el.getAttribute('aria-label') || '';
          const labelText = findLabel(el);
          const rawText = tag === 'select'
            ? ''
            : (el.innerText || el.value || '').trim().replace(/\\s+/g, ' ').slice(0, 100);
          const accessibleName = (labelText || ariaLabel || rawText || placeholder || nameAttr || '').slice(0, 100);
          const visible = isVisible(el);
          const enabled = !el.disabled;

          const candidates = [];
          if (tid) candidates.push({{ selector: `[data-testid="${{cssEscapeIdent(tid)}}"]`, strategy: 'data-testid' }});
          if (id) candidates.push({{ selector: `#${{cssEscapeIdent(id)}}`, strategy: 'id' }});
          if (nameAttr && ['input', 'select', 'textarea'].includes(tag)) {{
            candidates.push({{ selector: `${{tag}}[name="${{cssEscapeIdent(nameAttr)}}"]`, strategy: 'name' }});
          }}
          if (ariaLabel) {{
            candidates.push({{ selector: `${{tag}}[aria-label="${{cssEscapeIdent(ariaLabel)}}"]`, strategy: 'aria-label' }});
          }}
          if (placeholder && tag === 'input') {{
            candidates.push({{ selector: `input[placeholder="${{cssEscapeIdent(placeholder)}}"]`, strategy: 'placeholder' }});
          }}
          if (tag === 'a' && el.getAttribute('href')) {{
            const hrefAttr = el.getAttribute('href');
            if (hrefAttr && hrefAttr.length < 100) {{
              candidates.push({{ selector: `a[href="${{cssEscapeIdent(hrefAttr)}}"]`, strategy: 'href' }});
            }}
          }}

          const parentCtx = findParentContext(el);
          const verifiedCandidates = [];
          for (const c of candidates) {{
            const mc = countMatches(c.selector);
            if (mc > 0) {{
              verifiedCandidates.push({{
                selector: c.selector,
                strategy: c.strategy,
                match_count: mc,
                global_match_count: mc,
                is_unique: mc === 1,
                is_globally_unique: mc === 1,
                is_scoped_unique: false,
              }});
            }}
          }}

          if (
            parentCtx &&
            parentCtx.parent_selector &&
            parentCtx.parent_match_count === 1 &&
            verifiedCandidates.length > 0 &&
            !verifiedCandidates[0].is_globally_unique
          ) {{
            const baseSel = verifiedCandidates[0].selector;
            const globalCnt = verifiedCandidates[0].global_match_count;
            const scoped = `${{parentCtx.parent_selector}} ${{baseSel}}`;
            const scopedCount = countMatches(scoped);
            if (scopedCount > 0) {{
              verifiedCandidates.unshift({{
                selector: scoped,
                strategy: 'scoped-container',
                match_count: scopedCount,
                global_match_count: globalCnt,
                scoped_match_count: scopedCount,
                is_unique: scopedCount === 1,
                is_globally_unique: false,
                is_scoped_unique: scopedCount === 1,
              }});
            }}
          }}

          let selectOptions = null;
          if (tag === 'select') {{
            selectOptions = Array.from(el.options || []).map(opt => ({{
              value: opt.value,
              label: (opt.label || opt.text || '').trim(),
              selected: Boolean(opt.selected),
              disabled: Boolean(opt.disabled),
            }}));
          }}

          const primary = verifiedCandidates.length > 0 ? verifiedCandidates[0] : null;
          interactive.push({{
            tag,
            form_index: el.form ? Array.prototype.indexOf.call(document.forms, el.form) : null,
            submits_form: Boolean(el.form && ['submit','image'].includes(el.type)),
            constraints: Object.fromEntries(['required','min','max','minlength','maxlength','pattern'].filter(k => el.hasAttribute(k)).map(k => [k, el.getAttribute(k)])),
            input_type: tag === 'input' ? (el.type || 'text').toLowerCase() : null,
            role: role || null,
            accessible_name: accessibleName || null,
            text: rawText || null,
            label: labelText || null,
            placeholder: placeholder || null,
            id: id || null,
            name: nameAttr || null,
            href: tag === 'a' ? (el.getAttribute('href') || null) : null,
            data_testid: tid || null,
            visible,
            enabled,
            parent_context: parentCtx,
            selectors: verifiedCandidates,
            primary_selector: primary ? primary.selector : null,
            primary_match_count: primary ? primary.match_count : 0,
            global_match_count: verifiedCandidates.length > 0 ? verifiedCandidates[verifiedCandidates.length - 1].global_match_count : 0,
            is_scoped_unique: Boolean(primary && primary.is_scoped_unique),
            select_options: selectOptions,
          }});
        }}

        const sections = Array.from(document.querySelectorAll('header, nav, main, section, aside, footer')).slice(0, 12).map((sec) => {{
          const h = sec.querySelector('h1, h2, h3');
          return {{
            tag: sec.tagName.toLowerCase(),
            testid: sec.getAttribute('data-testid') || null,
            heading: h ? (h.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 80) : null,
            text_preview: (sec.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 120),
          }};
        }});

        const forms = Array.from(document.querySelectorAll('form')).slice(0, 10).map((fm) => {{
          const sub = fm.querySelector('button[type="submit"], input[type="submit"], button:not([type])');
          return {{
            testid: fm.getAttribute('data-testid') || null,
            id: fm.id || null,
            action: fm.getAttribute('action') || null,
            fields_count: fm.querySelectorAll('input, select, textarea').length,
            submit_label: sub ? (sub.innerText || sub.value || '').trim().slice(0, 60) : null,
          }};
        }});

        const landmarks = {{
          forms: document.querySelectorAll('form').length,
          tables: document.querySelectorAll('table').length,
          navs: document.querySelectorAll('nav').length,
          buttons: document.querySelectorAll('button').length,
          inputs: document.querySelectorAll('input, select, textarea').length,
        }};

        return {{
          title,
          meta_description: metaDesc,
          headings: h1Texts,
          body_text_length: bodyTextLen,
          body_low: bodyLow,
          has_auth_gate_ui: Boolean(
            document.querySelector('[data-testid*="auth-required"], [data-testid*="login-prompt"]') ||
            (/sign in required|please log in|unauthorized|admin access required|log in to view/i.test(bodyLow) && !document.querySelector('table, [data-testid*="grid"]'))
          ),
          has_not_found_ui: Boolean(
            document.querySelector('[data-testid*="not-found"]') ||
            /404\\s*[-—]?\\s*(page\\s+)?not found/i.test(bodyLow)
          ),
          internal_links: internalHrefs.slice(0, 70),
          sections,
          forms,
          elements: interactive,
          landmarks,
        }};
      }});

      const redirectedToAuth = redirected && (finalKey.includes('/login') || finalKey.includes('/signin')) && !reqKey.includes('/login') && !reqKey.includes('/register');
      const authRestricted = (status === 401 || status === 403) || redirectedToAuth;

      let accessibilityStatus = 'explored';
      if (status !== null && status >= 500) {{
        accessibilityStatus = 'failed';
      }} else if (status === 404 || snapshot.has_not_found_ui) {{
        accessibilityStatus = 'inaccessible';
      }} else if (status === 403) {{
        accessibilityStatus = 'role_restricted';
      }} else if (authRestricted) {{
        accessibilityStatus = 'auth_required';
        limitations.push(`Route ${{reqKey}} requires authentication (status=${{status || finalKey}}).`);
      }} else if (consoleErrors.length > 0 || pageErrors.length > 0 || currentRouteApiList.some(r => r.status >= 500)) {{
        accessibilityStatus = 'partial';
      }}

      // Discover internal links + 1 sample concrete path per dynamic prefix (/products/*, /category/*)
      for (const lnk of snapshot.internal_links || []) {{
        discoveredLinks.add(lnk.href);
        if (!isSafeStaticCandidate(lnk.href)) continue;
        const k = normalizePathKey(lnk.fullUrl);
        if (queuedKeys.has(k)) continue;
        const dynPrefix = pathPrefixPattern(lnk.pathname);
        if (dynPrefix !== lnk.pathname) {{
          if (seenDynamicSamples.has(dynPrefix)) continue;
          seenDynamicSamples.add(dynPrefix);
        }}
        if (queue.length < MAX_PAGES * 3) {{
          queuedKeys.add(k);
          if (dynPrefix !== lnk.pathname) queue.splice(idx + 1, 0, lnk.fullUrl);
          else queue.push(lnk.fullUrl);
        }}
      }}

      pagesReport.push({{
        requested_route: reqKey,
        final_route: finalKey,
        url: finalUrl,
        http_status: status,
        security_observation: await securityObservation(page, response, entryOrigin, currentRouteApiList).catch(() => null),
        load_time_ms: loadMs,
        accessibility_status: accessibilityStatus,
        title: snapshot.title,
        meta_description: snapshot.meta_description,
        headings: snapshot.headings,
        body_text_length: snapshot.body_text_length,
        redirected,
        auth_restricted: authRestricted,
        sections: snapshot.sections,
        forms: snapshot.forms,
        landmarks: snapshot.landmarks,
        elements: snapshot.elements,
        page_api_calls: currentRouteApiList,
        console_errors: [...consoleErrors, ...pageErrors],
      }});
    }}
  }} catch (fatal) {{
    entryError = fatal && fatal.message ? fatal.message : String(fatal);
  }} finally {{
    if (browser) await browser.close().catch(() => {{}});
  }}

  console.log(JSON.stringify({{
    reachable: entryReachable,
    http_status: entryStatus,
    error: entryError,
    mutating_requests_sent: 0,
    blocked_mutations: blockedMutations,
    pages: pagesReport,
    discovered_links: Array.from(discoveredLinks).slice(0, 120),
    observed_api_requests: observedApiRequests.slice(0, 200),
    limitations,
  }}));
}})();
"""
    return _builder


def explore_live_app_sync(
    target_url: str,
    candidate_routes: Optional[List[str]] = None,
    max_pages: int = _MAX_PAGES_TO_EXPLORE,
    timeout_ms: int = 10000,
) -> Dict[str, Any]:
    """Synchronously execute read-only Playwright exploration against `target_url`."""
    exec_env = get_execution_environment()
    resolved_url = resolve_execution_url(target_url)
    candidates = [r for r in (candidate_routes or []) if isinstance(r, str)]

    try:
        builder = _build_explorer_script(
            entry_url=resolved_url,
            candidate_paths=candidates[:40],
            max_pages=max_pages,
            timeout_ms=timeout_ms,
        )
        total_timeout_s = max(35, min(110, max_pages * 5 + 20))
        data, raw_err = _run_node_playwright_script(builder, timeout_s=total_timeout_s)
    except Exception as exc:
        log.warning("project_live_explorer.runner_error", url=resolved_url, error=str(exc))
        return {
            "reachable": False,
            "original_url": target_url,
            "resolved_url": resolved_url,
            "execution_env": exec_env,
            "error": f"Live explorer failed to start browser: {exc}",
            "mutating_requests_sent": 0,
            "pages": [],
            "discovered_links": [],
            "observed_api_requests": [],
            "limitations": [str(exc)],
        }

    if not data:
        return {
            "reachable": False,
            "original_url": target_url,
            "resolved_url": resolved_url,
            "execution_env": exec_env,
            "error": raw_err or f"Unable to connect to running application at {resolved_url}.",
            "mutating_requests_sent": 0,
            "pages": [],
            "discovered_links": [],
            "observed_api_requests": [],
            "limitations": [raw_err or "Browser exploration produced no output."],
        }

    data["original_url"] = target_url
    data["resolved_url"] = resolved_url
    data["execution_env"] = exec_env
    return data


async def explore_live_app(
    target_url: str,
    candidate_routes: Optional[List[str]] = None,
    max_pages: int = _MAX_PAGES_TO_EXPLORE,
    timeout_ms: int = 10000,
) -> Dict[str, Any]:
    """Async wrapper running read-only Playwright exploration in a worker thread."""
    return await asyncio.to_thread(
        explore_live_app_sync,
        target_url,
        candidate_routes,
        max_pages,
        timeout_ms,
    )

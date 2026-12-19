// Runs in the existing analyzer process. Reads one observed document, never fetches.
async function securityObservation(page, response, entryOrigin, apiList) {
  if (!response || new URL(response.url()).origin !== entryOrigin || new URL(page.url()).origin !== entryOrigin) return null;
  const safePath = p => /^\/[a-zA-Z0-9_./~-]{0,180}$/.test(p) && !p.includes('//') && !/(?:[\w-]{40,}|AKIA[A-Z0-9]{16})/.test(p);
  if (!safePath(new URL(response.url()).pathname)) return null;
  const entries = await response.headersArray();
  const values = key => entries.filter(h => h.name.toLowerCase() === key).map(h => h.value);
  const value = key => values(key).join(',').toLowerCase();
  const policies = values('content-security-policy').map(p => p.toLowerCase().split(';').map(d => d.trim().split(/\s+/)));
  const frame = policies.flat().filter(d => d[0] === 'frame-ancestors');
  function restrictsScripts(policy) {
    const rule = policy.find(d => d[0] === 'script-src') || policy.find(d => d[0] === 'default-src');
    return rule?.length > 1 && !rule.slice(1).some(v => ["*", "'unsafe-inline'", "'unsafe-eval'", "data:", "https:", "http:"].includes(v));
  }
  const cookieFlags = [];
  for (const c of values('set-cookie')) {
    const [pair,...attributes] = c.split(';');
    if (!/(?:session|connect\.sid|(?:^|[-_])sid$|^jwt$|(?:access|auth|refresh)[-_]?token)/i.test(pair.split('=')[0])) continue;
    const flags = attributes.map(a => a.trim().toLowerCase());
    cookieFlags.push({http_only: flags.includes('httponly'), secure: flags.includes('secure'),
      same_site: flags.find(a => /^samesite=(strict|lax|none)$/.test(a))?.split('=')[1] || 'unspecified'});
  }
  const tls = await response.securityDetails().catch(() => null);
  const dom = await page.evaluate(expectedOrigin => {
    if (location.origin !== expectedOrigin) return null;
    const text = (document.body?.innerText || '').slice(0, 65536);
    const disclosures = [];
    if (/Traceback \(most recent call last\)|\bat [\w.$<>]+ \([^\n()]+:\d+:\d+\)/.test(text)) disclosures.push('stack trace signature');
    if (/SQLSTATE\[[A-Z0-9]{5}\]|sqlite3\.OperationalError|ORA-\d{5}/.test(text)) disclosures.push('database error signature');
    if (/-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\bAKIA[A-Z0-9]{16}\b/.test(text)) disclosures.push('credential-shaped marker');
    return {disclosures, mixed_content: location.protocol === 'https:' && [...document.querySelectorAll('script[src],link[rel=stylesheet][href],img[src],iframe[src]')].some(el => /^http:\/\//i.test(el.src || el.href || ''))};
  }, entryOrigin);
  if (!dom || new URL(page.url()).origin !== entryOrigin) return null;
  const allowOrigin = value('access-control-allow-origin');
  const referrer = value('referrer-policy').split(',').map(x => x.trim()).pop();
  const path = new URL(response.url()).pathname;
  return {origin:entryOrigin, path, captured_at:Math.floor(Date.now()/1000), status:response.status(),
    csp:policies.length > 0, csp_script_policy:policies.some(restrictsScripts),
    frame_control: ['deny','sameorigin'].includes(value('x-frame-options')) || frame.some(d => d.length > 1 && !d.includes('*')),
    hsts: /(?:^|;)\s*max-age=[1-9][0-9]*(?:;|$)/i.test(value('strict-transport-security')),
    nosniff: value('x-content-type-options') === 'nosniff',
    referrer: ['no-referrer','same-origin','strict-origin','strict-origin-when-cross-origin','origin','origin-when-cross-origin'].includes(referrer),
    permissions: values('permissions-policy').some(v => v.trim().length > 0),
    cors_wildcard: allowOrigin === '*', cors_credentials: value('access-control-allow-credentials') === 'true',
    cors_broad_methods: /\*|\b(?:delete|put|patch|trace)\b/i.test(value('access-control-allow-methods')),
    cors_all_headers: value('access-control-allow-headers').split(',').some(s => s.trim()==='*'),
    api:apiList.filter(r => r.same_origin && safePath(r.pathname)).slice(0,60).map(r => ({method:r.method, path:r.pathname, status:r.status})),
    cookies:cookieFlags.slice(0,20), tls:tls ? {expires:tls.validTo, starts:tls.validFrom} : null, ...dom};
}

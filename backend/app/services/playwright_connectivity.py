"""
Environment-aware target URL resolution and Playwright connectivity verification.

Detects whether Playwright executes natively on the host OS (e.g., Windows) or inside
a Docker container, adapts loopback / host.docker.internal hostnames accordingly,
and verifies target reachability by launching Playwright Chromium before running tests.
"""
import json
import os
import platform
import shutil
import socket
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse, urlunparse

import structlog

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
        node_exe, _, node_modules_dir = resolve_playwright_runner()
    except RuntimeError as exc:
        return ConnectivityResult(
            reachable=False,
            original_url=target_url,
            resolved_url=resolved_url,
            execution_env=exec_env,
            error=str(exc),
        )

    tmp_dir = tempfile.mkdtemp(prefix="ts_probe_")
    try:
        probe_script = os.path.join(tmp_dir, "probe.js")
        pw_pkg = os.path.join(node_modules_dir, "playwright").replace("\\", "/")
        pw_test_pkg = os.path.join(node_modules_dir, "@playwright", "test").replace("\\", "/")

        script_body = f"""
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
        with open(probe_script, "w", encoding="utf-8") as f:
            f.write(script_body)

        proc_env = {
            **os.environ,
            "NODE_PATH": node_modules_dir,
        }
        custom_browser_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
        if custom_browser_path and custom_browser_path != "0":
            proc_env["PLAYWRIGHT_BROWSERS_PATH"] = custom_browser_path
        elif "PLAYWRIGHT_BROWSERS_PATH" in proc_env and proc_env["PLAYWRIGHT_BROWSERS_PATH"] == "0":
            del proc_env["PLAYWRIGHT_BROWSERS_PATH"]

        proc = subprocess.run(
            [node_exe, probe_script],
            capture_output=True,
            text=True,
            cwd=tmp_dir,
            timeout=max(20, int(timeout_ms / 1000) + 10),
            env=proc_env,
        )

        stdout_lines = [line.strip() for line in (proc.stdout or "").splitlines() if line.strip()]
        payload = None
        for line in reversed(stdout_lines):
            if line.startswith("{") and line.endswith("}"):
                try:
                    payload = json.loads(line)
                    break
                except json.JSONDecodeError:
                    pass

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

        raw_err = (proc.stderr or proc.stdout or f"Probe exited with code {proc.returncode}").strip()
        return ConnectivityResult(
            reachable=False,
            original_url=target_url,
            resolved_url=resolved_url,
            execution_env=exec_env,
            error=f"Playwright connectivity probe failed ({exec_env}): {raw_err}",
        )
    except subprocess.TimeoutExpired:
        return ConnectivityResult(
            reachable=False,
            original_url=target_url,
            resolved_url=resolved_url,
            execution_env=exec_env,
            error=f"Timed out trying to reach '{resolved_url}' from Playwright ({exec_env}).",
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

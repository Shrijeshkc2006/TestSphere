"""
AI service — Single-request Gemini-backed test plan generation.

Architecture & guarantees:
- Executes EXACTLY ONE outbound Gemini generation call per test-plan submission
  via Google's official SDK (`google-generativeai`) with transport-level retries
  disabled (`request_options={"retry": None}`).
- Uses native Gemini JSON mode (`response_mime_type="application/json"`) with full
  65,536-token output capacity so large multi-scenario plans complete in one response.
- Performs all structural & schema validation locally with Pydantic.
- Handles HTTP 429 / ResourceExhausted explicitly via `AIQuotaExceededError`, extracting
  Google's `retryDelay` without triggering immediate retry storms.
- Detects `MAX_TOKENS` truncation cleanly rather than returning incomplete plans.
"""
import json
import math
import re
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any, Iterator, Union

import google.generativeai as genai
import structlog
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from app.config import settings

log = structlog.get_logger()

_VALID_ACTION_TYPES = {
    "navigate",
    "click",
    "fill",
    "assert_text",
    "assert_visible",
    "assert_url",
    "wait",
    "screenshot",
    "hover",
    "select",
    "check",
    "uncheck",
}

_ACTION_ALIASES = {
    "goto": "navigate",
    "open": "navigate",
    "visit": "navigate",
    "type": "fill",
    "input": "fill",
    "enter": "fill",
    "press_click": "click",
    "tap": "click",
    "assert": "assert_visible",
    "verify_visible": "assert_visible",
    "verify_text": "assert_text",
    "expect_text": "assert_text",
    "verify_url": "assert_url",
    "expect_url": "assert_url",
}

_VALID_PRIORITIES = {"critical", "high", "medium", "low"}
_VALID_TEST_TYPES = {"UI", "API", "authentication", "security", "database"}


# ---------------------------------------------------------------------------
# Outbound call instrumentation (for observability & verification tests)
# ---------------------------------------------------------------------------

class _CallMetrics:
    def __init__(self) -> None:
        self.outbound_requests: int = 0
        self.last_model: Optional[str] = None
        self.last_elapsed_ms: int = 0

    def reset(self) -> None:
        self.outbound_requests = 0
        self.last_model = None
        self.last_elapsed_ms = 0


_metrics = _CallMetrics()


def get_outbound_request_count() -> int:
    """Return total outbound Gemini generate_content calls recorded in this process."""
    return _metrics.outbound_requests


@contextmanager
def track_gemini_requests() -> Iterator[_CallMetrics]:
    """Context manager to assert exact outbound Gemini calls during tests."""
    start_count = _metrics.outbound_requests
    tracker = _CallMetrics()
    try:
        yield tracker
    finally:
        tracker.outbound_requests = _metrics.outbound_requests - start_count
        tracker.last_model = _metrics.last_model
        tracker.last_elapsed_ms = _metrics.last_elapsed_ms


# ---------------------------------------------------------------------------
# Explicit AI error hierarchy
# ---------------------------------------------------------------------------

class AIServiceError(Exception):
    """Base error for AI test plan generation failures."""


class AIConfigurationError(AIServiceError):
    """Raised when required AI configuration (e.g., GOOGLE_API_KEY or model) is invalid/missing."""


class AIConnectivityError(AIServiceError):
    """Raised when Google Gemini API calls fail due to auth, network, quota, or model errors."""


class AIQuotaExceededError(AIConnectivityError):
    """Raised when Google Gemini returns 429 / ResourceExhausted quota limit exceeded."""

    def __init__(self, message: str, retry_after_seconds: Optional[int] = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class AIResponseFormatError(AIServiceError):
    """Raised when Gemini responds, but output is truncated or invalid JSON/schema."""


# ---------------------------------------------------------------------------
# Pydantic output schemas
# ---------------------------------------------------------------------------

class AITestStep(BaseModel):
    order: int = 1
    title: str
    description: Optional[str] = None
    action_type: str
    selector: Optional[str] = None
    value: Optional[str] = None
    assertion: Optional[str] = None
    timeout_ms: int = 30000
    retry_count: int = 2
    is_sensitive: bool = False
    test_case_id: Optional[str] = None

    @field_validator("action_type")
    @classmethod
    def normalize_action_type(cls, v: str) -> str:
        norm = (v or "").strip().lower()
        norm = _ACTION_ALIASES.get(norm, norm)
        if norm not in _VALID_ACTION_TYPES:
            raise ValueError(
                f"Unsupported action_type '{v}'. Must be one of: {', '.join(sorted(_VALID_ACTION_TYPES))}"
            )
        return norm


class AITestCase(BaseModel):
    id: str
    name: str
    description: str = ""
    category: str = "Functional"
    priority: str = "medium"
    test_type: str = "UI"
    preconditions: List[str] = Field(default_factory=list)
    steps: List[str] = Field(default_factory=list)
    expected_result: str = ""
    selectors: List[Union[str, Dict[str, Any]]] = Field(default_factory=list)
    execution_metadata: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("preconditions", mode="before")
    @classmethod
    def normalize_preconditions(cls, v: Any) -> List[str]:
        if v is None:
            return []
        if not isinstance(v, list):
            raise ValueError("preconditions must be a list of strings")
        return [str(item) for item in v]

    @field_validator("execution_metadata", mode="before")
    @classmethod
    def normalize_case_metadata(cls, v: Any) -> Dict[str, Any]:
        if v is None:
            return {}
        if not isinstance(v, dict):
            raise ValueError("execution_metadata must be an object")
        return v

    @field_validator("selectors", mode="before")
    @classmethod
    def normalize_selectors(cls, v: Any) -> List[Union[str, Dict[str, Any]]]:
        if v is None:
            return []
        if not isinstance(v, list):
            raise ValueError("selectors must be a list or null")

        normalized: List[Union[str, Dict[str, Any]]] = []
        for item in v:
            if isinstance(item, str):
                if not item.strip():
                    raise ValueError("selectors entries cannot be blank strings")
                normalized.append(item)
            elif isinstance(item, dict):
                selector_value_keys = (
                    "selector",
                    "css",
                    "xpath",
                    "locator",
                    "value",
                    "text",
                    "label",
                    "role",
                    "target",
                    "testid",
                    "data_testid",
                    "id",
                )
                if not item or not any(
                    isinstance(item.get(k), str) and item[k].strip()
                    for k in selector_value_keys
                ):
                    raise ValueError(
                        "selector object must include a non-empty selector value field"
                    )
                normalized.append(item)
            else:
                raise ValueError(
                    f"Unsupported selector entry type '{type(item).__name__}'; expected string or object"
                )
        return normalized

    @field_validator("priority")
    @classmethod
    def normalize_priority(cls, v: str) -> str:
        norm = (v or "medium").strip().lower()
        return norm if norm in _VALID_PRIORITIES else "medium"

    @field_validator("test_type")
    @classmethod
    def normalize_test_type(cls, v: str) -> str:
        raw = (v or "UI").strip()
        lower = raw.lower()
        mapping = {
            "ui": "UI",
            "api": "API",
            "auth": "authentication",
            "authentication": "authentication",
            "security": "security",
            "db": "database",
            "database": "database",
        }
        return mapping.get(lower, raw if raw in _VALID_TEST_TYPES else "UI")

    @field_validator("steps", mode="before")
    @classmethod
    def normalize_case_steps(cls, v: Any) -> List[str]:
        if not isinstance(v, list):
            return []
        normalized: List[str] = []
        for idx, item in enumerate(v, start=1):
            if isinstance(item, dict):
                step_text = item.get("title") or item.get("description") or item.get("action") or json.dumps(item)
                normalized.append(f"{idx}. {step_text}")
            else:
                normalized.append(str(item))
        return normalized


class AITestPlan(BaseModel):
    name: str
    total_test_cases: int = 0
    test_cases: List[AITestCase] = Field(default_factory=list)
    steps: List[AITestStep]
    assumptions: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    execution_metadata: Dict[str, Any] = Field(default_factory=dict)
    is_fallback: bool = False

    @field_validator("assumptions", "warnings", mode="before")
    @classmethod
    def normalize_plan_string_lists(cls, v: Any) -> List[str]:
        if v is None:
            return []
        if not isinstance(v, list):
            raise ValueError("Expected a list of strings")
        return [str(item) for item in v]

    @field_validator("execution_metadata", mode="before")
    @classmethod
    def normalize_plan_metadata(cls, v: Any) -> Dict[str, Any]:
        if v is None:
            return {}
        if not isinstance(v, dict):
            raise ValueError("execution_metadata must be an object")
        return v

    @field_validator("steps")
    @classmethod
    def validate_steps_non_empty(cls, v: List[AITestStep]) -> List[AITestStep]:
        if not v:
            raise ValueError("Test plan must contain at least one executable step")
        for idx, step in enumerate(v, start=1):
            step.order = idx
        return v

    @model_validator(mode="after")
    def ensure_structured_test_cases(self) -> "AITestPlan":
        # Guarantee unique test case IDs and populate fallback summary if omitted
        seen_ids = set()
        for idx, tc in enumerate(self.test_cases, start=1):
            base_id = (tc.id or f"TC-{idx:03d}").strip()
            candidate = base_id
            suffix = 1
            while candidate in seen_ids:
                suffix += 1
                candidate = f"{base_id}-{suffix}"
            tc.id = candidate
            seen_ids.add(candidate)

        if not self.test_cases and self.steps:
            self.test_cases = [
                AITestCase(
                    id=f"TC-{idx:03d}",
                    name=step.title,
                    description=step.description or step.title,
                    category="End-to-End",
                    priority="medium",
                    test_type="UI",
                    preconditions=["Target application is accessible"],
                    steps=[f"1. {step.action_type}: {step.title}"],
                    expected_result=step.assertion or f"Step '{step.title}' completes without error",
                    selectors=[step.selector] if step.selector else [],
                    execution_metadata={"step_order": step.order},
                )
                for idx, step in enumerate(self.steps, start=1)
            ]

        self.total_test_cases = len(self.test_cases)
        return self


# ---------------------------------------------------------------------------
# Prompt templates (single-call complete plan synthesis)
# ---------------------------------------------------------------------------

_PLAN_SYSTEM_PROMPT = """You are an expert QA architect generating a complete, single-response structured test plan for Playwright and end-to-end verification.

CRITICAL RULES:
1. Cover EVERY testing scenario requested by the user inside THIS SINGLE JSON response. Never drop scenarios or collapse 40-50 scenarios into 3 generic steps.
2. Produce:
   - `test_cases`: Complete structured test case definitions with unique IDs (`TC-001`, `TC-002`, ...), `name`, `description`, `category`, `priority` (`critical|high|medium|low`), `test_type` (`UI|API|authentication|security|database`), `preconditions`, numbered `steps`, `expected_result`, `selectors`, and `execution_metadata`.
   - `steps`: Complete sequential Playwright-executable steps covering the journeys (`navigate`, `click`, `fill`, `select`, `check`, `uncheck`, `assert_text`, `assert_visible`, `assert_url`, `wait`, `screenshot`, `hover`), linking `test_case_id` where relevant.
3. Keep descriptions crisp and concise so large 40-50 scenario suites easily fit within output token limits.
4. Prefer stable selectors (`[data-testid="..."]`, `#id`, ARIA role/label/placeholder) over brittle CSS paths.
5. Set `"is_sensitive": true` for passwords or payment fields.
6. Return ONLY valid raw JSON matching the schema — no markdown fences or extra prose."""

_PLAN_USER_TEMPLATE = """Target URL: {target_url}
Framework: {framework}

User requirements:
{requirements}

Additional context:
{context}

Return a single JSON object matching this exact schema:
{{
  "name": "descriptive test plan title",
  "total_test_cases": 1,
  "test_cases": [
    {{
      "id": "TC-001",
      "name": "concise test case title",
      "description": "what this scenario verifies",
      "category": "Authentication|Catalog|Cart|Checkout|Admin|Security|API",
      "priority": "critical|high|medium|low",
      "test_type": "UI|API|authentication|security|database",
      "preconditions": ["required initial state"],
      "steps": ["1. Navigate to page", "2. Perform action", "3. Assert outcome"],
      "expected_result": "exact expected outcome",
      "selectors": ["[data-testid='example']"],
      "execution_metadata": {{"estimated_duration_s": 10, "requires_auth": false}}
    }}
  ],
  "steps": [
    {{
      "order": 1,
      "test_case_id": "TC-001",
      "title": "short step title",
      "description": "concise action detail",
      "action_type": "navigate|click|fill|assert_text|assert_visible|assert_url|wait|screenshot|hover|select|check|uncheck",
      "selector": "CSS or data-testid selector or null",
      "value": "value to fill/select/navigate or null",
      "assertion": "expected text or URL regex or null",
      "timeout_ms": 30000,
      "retry_count": 2,
      "is_sensitive": false
    }}
  ],
  "assumptions": ["assumptions made"],
  "warnings": ["sensitive or destructive operations"],
  "execution_metadata": {{"coverage_areas": ["UI", "API"], "parallelizable": false}}
}}"""

_EXPLAIN_SYSTEM_PROMPT = """You are an expert QA engineer diagnosing Playwright end-to-end test failures.
Provide concise, accurate root-cause analysis and prioritized fix suggestions in plain text."""

_SELECTOR_SYSTEM_PROMPT = """You are an expert Playwright selector engineer.
Return ONLY a valid JSON array of alternative selector suggestions ranked by confidence."""


# ---------------------------------------------------------------------------
# Helpers: error parsing, retry-delay extraction, JSON cleanup
# ---------------------------------------------------------------------------

def _extract_retry_delay_seconds(exc: Exception) -> Optional[int]:
    """Parse Google's suggested retry delay from 429 / ResourceExhausted errors."""
    msg = str(exc)
    patterns = [
        r"retry in\s+(\d+(?:\.\d+)?)\s*s",
        r"retry_delay\s*\{\s*seconds:\s*(\d+)",
        r"retry after\s+(\d+(?:\.\d+)?)\s*s",
    ]
    for pat in patterns:
        match = re.search(pat, msg, re.IGNORECASE)
        if match:
            return max(1, int(math.ceil(float(match.group(1)))))
    return None


def _is_quota_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    cls_name = type(exc).__name__.lower()
    return (
        "resourceexhausted" in cls_name
        or "429" in msg
        or "quota" in msg
        or "rate limit" in msg
        or "requests per minute" in msg
    )


def _is_auth_or_model_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    cls_name = type(exc).__name__.lower()
    return any(
        marker in cls_name or marker in msg
        for marker in (
            "notfound",
            "404",
            "permissiondenied",
            "unauthenticated",
            "invalidargument",
            "401",
            "403",
            "api_key_invalid",
            "api key not valid",
        )
    )


def _clean_json_text(raw: str) -> str:
    """Strip markdown code fences and isolate JSON payload."""
    text = (raw or "").strip()
    fence_match = re.match(r"^```(?:json)?\s*\n(.*?)\n?```\s*$", text, re.DOTALL | re.IGNORECASE)
    if fence_match:
        return fence_match.group(1).strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        if "```" in text:
            text = text.rsplit("```", 1)[0]
    return text.strip()


def _normalize_model_name(model_name: Optional[str]) -> str:
    chosen = (model_name or settings.GEMINI_MODEL or "gemini-2.5-flash").strip()
    if chosen.startswith("models/"):
        return chosen[len("models/"):]
    return chosen


# ---------------------------------------------------------------------------
# Direct single-call Gemini client (zero hidden retry amplification)
# ---------------------------------------------------------------------------

async def _execute_gemini_generation(
    model_name: str,
    prompt: str,
    system_prompt: str,
    *,
    json_mode: bool = True,
) -> str:
    """
    Execute a single outbound `generate_content_async` request with Google's SDK.
    Transport retries are explicitly disabled (`retry=None`) so 1 call here =
    1 outbound HTTP/gRPC request to Gemini.
    """
    genai.configure(api_key=settings.GOOGLE_API_KEY)
    gen_config_kwargs: Dict[str, Any] = {
        "temperature": 0.2,
        "max_output_tokens": 65536,
    }
    if json_mode:
        gen_config_kwargs["response_mime_type"] = "application/json"

    model = genai.GenerativeModel(
        model_name=model_name,
        system_instruction=system_prompt,
        generation_config=genai.GenerationConfig(**gen_config_kwargs),
    )

    _metrics.outbound_requests += 1
    _metrics.last_model = model_name

    response = await model.generate_content_async(
        prompt,
        request_options={"retry": None, "timeout": 120},
    )

    # Detect output token truncation explicitly instead of silently parsing partial JSON
    candidates = getattr(response, "candidates", None) or []
    if candidates:
        finish_reason = getattr(candidates[0], "finish_reason", None)
        finish_name = getattr(finish_reason, "name", str(finish_reason)).upper()
        if "MAX_TOKENS" in finish_name or finish_reason == 2:
            raise AIResponseFormatError(
                f"Gemini ({model_name}) output exceeded max_output_tokens limit before completing the JSON test plan. "
                "Split large requirements into smaller batches rather than generating truncated plans."
            )

    text = getattr(response, "text", None)
    if text is not None:
        return text
    if candidates and getattr(candidates[0], "content", None):
        parts = getattr(candidates[0].content, "parts", []) or []
        return "\n".join(getattr(p, "text", "") for p in parts if getattr(p, "text", ""))
    return ""


async def _invoke_gemini(
    prompt: str,
    system_prompt: str,
    *,
    json_mode: bool = True,
) -> tuple[str, str]:
    """
    Invoke the configured Gemini model with strictly ONE outbound generation request.
    Never probes multiple fallback models or retries 429 quota errors automatically.
    Returns (response_text, model_used).
    """
    if not settings.AI_AVAILABLE:
        raise AIConfigurationError(
            "GOOGLE_API_KEY is not configured. Please set GOOGLE_API_KEY in backend/.env."
        )

    model_name = _normalize_model_name(settings.GEMINI_MODEL)
    t0 = time.monotonic()
    log.info("ai_service.request_started", model=model_name)

    try:
        raw = await _execute_gemini_generation(
            model_name=model_name,
            prompt=prompt,
            system_prompt=system_prompt,
            json_mode=json_mode,
        )
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        _metrics.last_elapsed_ms = elapsed_ms
        log.info(
            "ai_service.request_succeeded",
            model=model_name,
            elapsed_ms=elapsed_ms,
            response_chars=len(raw),
            outbound_requests=_metrics.outbound_requests,
        )
        return raw, model_name
    except AIResponseFormatError:
        raise
    except Exception as exc:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        _metrics.last_elapsed_ms = elapsed_ms
        log.error(
            "ai_service.api_error",
            model=model_name,
            elapsed_ms=elapsed_ms,
            error_type=type(exc).__name__,
            error=str(exc),
        )
        if _is_quota_error(exc):
            retry_after = _extract_retry_delay_seconds(exc)
            wait_hint = (
                f" Please wait ~{retry_after} seconds before trying again."
                if retry_after
                else " Please wait before submitting another generation request."
            )
            raise AIQuotaExceededError(
                f"Gemini quota exceeded (HTTP 429) for model '{model_name}'.{wait_hint}",
                retry_after_seconds=retry_after,
            ) from exc
        if _is_auth_or_model_error(exc):
            raise AIConfigurationError(
                f"Gemini configuration or model error for '{model_name}' ({type(exc).__name__}): {exc}"
            ) from exc
        raise AIConnectivityError(
            f"Google Gemini API request failed ({type(exc).__name__}): {exc}"
        ) from exc


# ---------------------------------------------------------------------------
# Emergency demo fallback (ONLY when DEMO_MODE=true)
# ---------------------------------------------------------------------------

def _demo_plan(requirements: str, target_url: str, reason: Optional[str] = None) -> AITestPlan:
    """Return an explicitly labeled emergency demo smoke-test plan (only when DEMO_MODE=true)."""
    url = (target_url or "").strip()
    nav_url = url if url else "http://localhost:3000"
    reason_note = reason or "DEMO_MODE is enabled or GOOGLE_API_KEY is not configured."
    return AITestPlan(
        name=f"[DEMO FALLBACK] Smoke test for {url or 'application'}",
        total_test_cases=1,
        test_cases=[
            AITestCase(
                id="TC-001",
                name="Emergency fallback smoke verification",
                description=f"Generic 3-step smoke check for {nav_url}",
                category="Smoke",
                priority="medium",
                test_type="UI",
                preconditions=[f"Target reachable at {nav_url}"],
                steps=["1. Navigate to target URL", "2. Verify body element visible", "3. Capture screenshot"],
                expected_result="Page renders without blank screen",
                selectors=["body"],
                execution_metadata={"is_fallback": True},
            )
        ],
        steps=[
            AITestStep(
                order=1,
                test_case_id="TC-001",
                title="Navigate to application",
                description=f"Navigate to {nav_url}",
                action_type="navigate",
                value=nav_url,
                timeout_ms=30000,
            ),
            AITestStep(
                order=2,
                test_case_id="TC-001",
                title="Verify page loaded",
                description="Assert page body element is visible",
                action_type="assert_visible",
                selector="body",
                timeout_ms=30000,
            ),
            AITestStep(
                order=3,
                test_case_id="TC-001",
                title="Capture screenshot",
                description="Capture page screenshot",
                action_type="screenshot",
                timeout_ms=30000,
            ),
        ],
        assumptions=[
            f"FALLBACK PLAN USED — NOT AI-GENERATED. Reason: {reason_note}",
            f"Target URL is accessible: {nav_url}",
        ],
        warnings=[
            "This is a generic 3-step emergency fallback smoke test, NOT an AI-generated test plan for your requirements.",
            "Ensure GOOGLE_API_KEY is valid and DEMO_MODE=false to generate dynamic Gemini test plans.",
        ],
        execution_metadata={"is_fallback": True, "api_calls_made": 0},
        is_fallback=True,
    )


# ---------------------------------------------------------------------------
# Main test plan synthesis entrypoint (1 Gemini request total)
# ---------------------------------------------------------------------------

async def generate_test_plan(
    requirements: str,
    target_url: Optional[str],
    framework: Optional[str] = None,
    context: Optional[str] = None,
    plan_name: Optional[str] = None,
) -> AITestPlan:
    """Generate a complete AI test plan from requirements in ONE Gemini API request."""
    if not settings.AI_AVAILABLE:
        log.warning("ai_service.missing_api_key", demo_mode=settings.DEMO_MODE)
        if settings.DEMO_MODE:
            plan = _demo_plan(
                requirements,
                target_url or "",
                reason="GOOGLE_API_KEY is not configured (DEMO_MODE=true).",
            )
            if plan_name:
                plan.name = f"[DEMO FALLBACK] {plan_name}"
            return plan
        raise AIConfigurationError(
            "Google Gemini API key (GOOGLE_API_KEY) is not configured. "
            "Set GOOGLE_API_KEY in backend/.env to generate AI test plans."
        )

    prompt = _PLAN_USER_TEMPLATE.format(
        target_url=target_url or "unknown",
        framework=framework or "unknown",
        requirements=requirements,
        context=context or "No additional context provided.",
    )

    try:
        raw, model_used = await _invoke_gemini(prompt, system_prompt=_PLAN_SYSTEM_PROMPT)
    except AIQuotaExceededError:
        raise
    except AIConnectivityError as exc:
        if settings.DEMO_MODE:
            log.warning("ai_service.connectivity_failed_demo_fallback", error=str(exc))
            plan = _demo_plan(requirements, target_url or "", reason=str(exc))
            if plan_name:
                plan.name = f"[DEMO FALLBACK] {plan_name}"
            return plan
        raise

    cleaned = _clean_json_text(raw)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        obj_match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if obj_match:
            try:
                data = json.loads(obj_match.group(0))
            except json.JSONDecodeError:
                log.error("ai_service.json_parse_error", model=model_used, error=str(exc), raw_preview=raw[:500])
                raise AIResponseFormatError(
                    f"Gemini ({model_used}) returned invalid JSON: {exc}"
                ) from exc
        else:
            log.error("ai_service.json_parse_error", model=model_used, error=str(exc), raw_preview=raw[:500])
            raise AIResponseFormatError(
                f"Gemini ({model_used}) returned non-JSON output: {exc}"
            ) from exc

    try:
        plan = AITestPlan.model_validate(data)
    except ValidationError as exc:
        log.error("ai_service.schema_validation_error", model=model_used, error=str(exc), data_preview=str(data)[:500])
        raise AIResponseFormatError(
            f"Gemini ({model_used}) response did not match test plan schema: {exc}"
        ) from exc

    plan.is_fallback = False
    if plan_name:
        plan.name = plan_name

    plan.execution_metadata = {
        **(plan.execution_metadata or {}),
        "model_used": model_used,
        "api_calls_made": 1,
        "total_test_cases": plan.total_test_cases,
        "total_steps": len(plan.steps),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }

    log.info(
        "ai_service.plan_generated",
        model=model_used,
        plan_name=plan.name,
        test_cases=plan.total_test_cases,
        steps=len(plan.steps),
    )
    return plan


async def explain_failure(
    step_title: str,
    error_message: str,
    selector: Optional[str],
    action_type: str,
    console_errors: Optional[List[str]] = None,
) -> str:
    """Generate a human-readable root-cause explanation for a step failure (on demand only)."""
    if not settings.AI_AVAILABLE:
        return f"Step '{step_title}' failed with: {error_message}. Configure GOOGLE_API_KEY for AI-powered root-cause analysis."

    prompt = f"""A Playwright test step failed. Provide a concise (2-3 sentence) root-cause explanation and prioritised fix suggestions.

Step: {step_title}
Action: {action_type}
Selector: {selector or 'N/A'}
Error: {error_message}
Console errors: {json.dumps(console_errors or [])}

Classify the failure as one of: LOCATOR_FAILURE | ASSERTION_FAILURE | NETWORK_ERROR | TIMEOUT | APP_ERROR | ENVIRONMENT_ERROR
Then explain the most likely cause and suggest 1-3 specific fixes."""

    try:
        response, _ = await _invoke_gemini(prompt, system_prompt=_EXPLAIN_SYSTEM_PROMPT, json_mode=False)
        return response
    except Exception as exc:
        log.warning("ai_service.explain_failure_error", error=str(exc))
        return f"AI explanation unavailable ({exc}). Original error: {error_message}"


async def suggest_alternative_selectors(
    original_selector: str,
    dom_context: str,
    action_type: str,
) -> List[Dict[str, Any]]:
    """Suggest alternative selectors for self-healing using the DOM context (on demand only)."""
    if not settings.AI_AVAILABLE:
        return []

    prompt = f"""A Playwright test step failed because the selector could not be found.
Suggest up to 5 alternative selectors ranked by confidence.

Failed selector: {original_selector}
Action type: {action_type}
DOM context (snippet):
{dom_context[:3000]}

Return JSON array:
[
  {{"selector": "...", "strategy": "role|label|text|attribute|css", "confidence": 0.9, "reasoning": "..."}}
]
Return ONLY the JSON array."""

    try:
        raw, _ = await _invoke_gemini(prompt, system_prompt=_SELECTOR_SYSTEM_PROMPT, json_mode=True)
        cleaned = _clean_json_text(raw)
        return json.loads(cleaned)
    except Exception as exc:
        log.warning("ai_service.selector_suggestion_error", error=str(exc))
        return []

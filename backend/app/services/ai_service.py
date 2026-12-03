"""
AI service — Single-request multi-provider test plan generation (Groq primary, Gemini optional).

Architecture & guarantees:
- Executes EXACTLY ONE outbound AI generation call per test-plan submission:
  - Primary (`AI_PROVIDER=groq`): OpenAI-compatible Chat Completions request via `httpx`
    to `https://api.groq.com/openai/v1/chat/completions` using strict `json_schema` output
    when supported by the configured model (e.g., `openai/gpt-oss-120b`), with zero retries.
  - Optional (`AI_PROVIDER=gemini`): Google's official SDK (`google-generativeai`) with
    transport-level retries disabled (`request_options={"retry": None}`).
- Never performs automatic provider fallback, model switching, or secondary repair calls.
- Performs all structural & schema validation locally with Pydantic.
- Handles HTTP 401/403, 429, 503, and 504 explicitly and detects output truncation cleanly.
"""
import asyncio
import json
import math
import re
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any, Iterator, Union

import google.generativeai as genai
import httpx
import structlog
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from app.config import settings
from app.services.project_intelligence_context import estimate_tokens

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
        self.last_provider: Optional[str] = None
        self.last_model: Optional[str] = None
        self.last_elapsed_ms: int = 0
        self.last_estimated_input_tokens: Optional[int] = None
        self.last_prompt_tokens: Optional[int] = None
        self.last_completion_tokens: Optional[int] = None
        self.last_total_tokens: Optional[int] = None

    def reset(self) -> None:
        self.outbound_requests = 0
        self.last_provider = None
        self.last_model = None
        self.last_elapsed_ms = 0
        self.last_estimated_input_tokens = None
        self.last_prompt_tokens = None
        self.last_completion_tokens = None
        self.last_total_tokens = None


_metrics = _CallMetrics()


def get_outbound_request_count() -> int:
    """Return total outbound AI generation calls recorded in this process."""
    return _metrics.outbound_requests


def get_last_token_usage() -> Dict[str, Optional[int]]:
    """Return token estimate and provider-reported usage for the latest AI request."""
    return {
        "estimated_input_tokens": _metrics.last_estimated_input_tokens,
        "prompt_tokens": _metrics.last_prompt_tokens,
        "completion_tokens": _metrics.last_completion_tokens,
        "total_tokens": _metrics.last_total_tokens,
    }


@contextmanager
def track_ai_requests() -> Iterator[_CallMetrics]:
    """Context manager to assert exact outbound AI calls during tests."""
    start_count = _metrics.outbound_requests
    tracker = _CallMetrics()
    try:
        yield tracker
    finally:
        tracker.outbound_requests = _metrics.outbound_requests - start_count
        tracker.last_provider = _metrics.last_provider
        tracker.last_model = _metrics.last_model
        tracker.last_elapsed_ms = _metrics.last_elapsed_ms
        tracker.last_estimated_input_tokens = _metrics.last_estimated_input_tokens
        tracker.last_prompt_tokens = _metrics.last_prompt_tokens
        tracker.last_completion_tokens = _metrics.last_completion_tokens
        tracker.last_total_tokens = _metrics.last_total_tokens


track_gemini_requests = track_ai_requests


# ---------------------------------------------------------------------------
# Explicit AI error hierarchy
# ---------------------------------------------------------------------------

class AIServiceError(Exception):
    """Base error for AI test plan generation failures."""


class AIConfigurationError(AIServiceError):
    """Raised when required AI configuration (e.g., API key, provider, or model) is invalid/missing."""


class AIAuthenticationError(AIConfigurationError):
    """Raised when the upstream AI provider rejects authentication credentials (HTTP 401/403)."""


class AIConnectivityError(AIServiceError):
    """Raised when upstream AI API calls fail due to network, quota, availability, or timeout errors."""


class AIQuotaExceededError(AIConnectivityError):
    """Raised when Google Gemini returns 429 / ResourceExhausted quota limit exceeded."""

    def __init__(
        self,
        message: str,
        retry_after_seconds: Optional[int] = None,
        is_daily_quota: bool = False,
    ) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
        self.is_daily_quota = is_daily_quota


class AIServiceUnavailableError(AIConnectivityError):
    """Raised when Google Gemini returns 503 / ServiceUnavailable due to transient upstream load."""


class AITimeoutError(AIConnectivityError):
    """Raised when Google Gemini returns 504 / DeadlineExceeded or exceeds request timeout."""


class AIResponseFormatError(AIServiceError):
    """Raised when Gemini responds, but output is truncated or invalid JSON/schema."""


# ---------------------------------------------------------------------------
# Pydantic output schemas
# ---------------------------------------------------------------------------

def _derive_step_title(raw: Dict[str, Any]) -> Optional[str]:
    """Derive a deterministic, meaning-preserving title only when existing fields carry real step context."""
    desc = str(raw.get("description") or "").strip()
    if desc:
        return desc[:255]

    action_raw = str(raw.get("action_type") or "").strip().lower()
    action = _ACTION_ALIASES.get(action_raw, action_raw)
    if action not in _VALID_ACTION_TYPES:
        return None

    selector = str(raw.get("selector") or "").strip()
    assertion = str(raw.get("assertion") or "").strip()
    is_sensitive = bool(raw.get("is_sensitive", False))
    value = "" if is_sensitive else str(raw.get("value") or "").strip()

    if action == "navigate" and value:
        return f"Navigate to {value}"[:255]
    if action == "click" and selector:
        return f"Click {selector}"[:255]
    if action == "fill" and selector:
        return f"Fill {selector}"[:255]
    if action == "select" and selector:
        return f"Select option in {selector}"[:255]
    if action in ("check", "uncheck") and selector:
        return f"{action.capitalize()} {selector}"[:255]
    if action == "hover" and selector:
        return f"Hover over {selector}"[:255]
    if action == "assert_visible" and selector:
        return f"Verify {selector} visible"[:255]
    if action == "assert_text":
        target = assertion or value or selector
        if target:
            return f"Assert text {target}"[:255]
    if action == "assert_url":
        target = assertion or value
        if target:
            return f"Assert URL {target}"[:255]
    if action == "wait":
        target = selector or value
        if target:
            return f"Wait for {target}"[:255]
    return None


def _parse_strict_int(
    value: Any,
    *,
    field_name: str,
    min_value: Optional[int] = None,
) -> int:
    """Validate integer fields strictly while deterministically normalizing unambiguous digit strings."""
    if value is None:
        raise ValueError(f"Field '{field_name}' is required and cannot be null (expected integer)")
    if isinstance(value, bool):
        raise ValueError(f"Field '{field_name}' cannot be boolean (expected integer)")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        stripped = value.strip()
        if not re.fullmatch(r"[+-]?\d+", stripped):
            raise ValueError(
                f"Field '{field_name}' received ambiguous non-integer string {value!r}; expected integer"
            )
        parsed = int(stripped)
    else:
        raise ValueError(
            f"Field '{field_name}' received invalid type '{type(value).__name__}'; expected integer"
        )
    if min_value is not None and parsed < min_value:
        raise ValueError(f"Field '{field_name}' must be >= {min_value}, got {parsed}")
    return parsed


class AITestStep(BaseModel):
    order: int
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

    @field_validator("order", mode="before")
    @classmethod
    def validate_step_order(cls, v: Any) -> int:
        return _parse_strict_int(v, field_name="order", min_value=1)

    @field_validator("timeout_ms", mode="before")
    @classmethod
    def validate_timeout_ms(cls, v: Any) -> int:
        return _parse_strict_int(v, field_name="timeout_ms", min_value=1)

    @field_validator("retry_count", mode="before")
    @classmethod
    def validate_retry_count(cls, v: Any) -> int:
        return _parse_strict_int(v, field_name="retry_count", min_value=0)

    @model_validator(mode="before")
    @classmethod
    def ensure_step_title(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        raw_title = data.get("title")
        if isinstance(raw_title, str) and raw_title.strip():
            updated = dict(data)
            updated["title"] = raw_title.strip()[:255]
            return updated

        derived = _derive_step_title(data)
        if derived:
            updated = dict(data)
            updated["title"] = derived
            return updated

        order_label = data.get("order", "unknown")
        state = "blank" if isinstance(raw_title, str) else "missing"
        raise ValueError(
            f"Step (order={order_label}) has {state} required 'title' and lacks sufficient fields "
            "(description, selector, value, or assertion) to preserve meaning."
        )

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
        out = dict(v)
        if "estimated_duration_s" in out and out["estimated_duration_s"] is not None:
            out["estimated_duration_s"] = _parse_strict_int(
                out["estimated_duration_s"],
                field_name="execution_metadata.estimated_duration_s",
                min_value=0,
            )
        return out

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

    @field_validator("total_test_cases", mode="before")
    @classmethod
    def validate_total_test_cases(cls, v: Any) -> int:
        return _parse_strict_int(v, field_name="total_test_cases", min_value=0)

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
1. Cover EVERY testing scenario (positive, negative, boundary, edge cases) requested by the user inside THIS SINGLE JSON response. Never drop scenarios or collapse multiple scenarios into a single `TC-001` entry.
2. Produce:
   - `test_cases`: ONE distinct entry per requested scenario with sequential unique IDs (`TC-001`, `TC-002`, ...), `name`, `description`, `category`, `priority` (`critical|high|medium|low`), `test_type` (`UI|API|authentication|security|database`), `preconditions`, numbered `steps`, `expected_result`, `selectors`, and `execution_metadata`. Set `total_test_cases` to match `len(test_cases)`.
   - `steps`: Complete sequential Playwright-executable steps across ALL `test_cases`, linking every step's `test_case_id` to its corresponding `TC-00X` entry.
   - CRITICAL STEP SCHEMA: EVERY step object in `steps` MUST contain a non-empty `"title"`, an unquoted JSON integer `"order"` (`1, 2, ... 60`, NEVER quoted `"60"`), AND ALL 11 required properties (`order`, `title`, `test_case_id`, `description`, `action_type`, `selector`, `value`, `assertion`, `timeout_ms`, `retry_count`, `is_sensitive`) in the exact same object structure — NEVER omit `"title"` or `"order"` and NEVER quote integer fields (`order`, `timeout_ms`, `retry_count`, `total_test_cases`, `estimated_duration_s`), even on large 100+ step plans.
   - CRITICAL: `steps[].action_type` MUST be strictly one of these 12 exact strings: `navigate`, `click`, `fill`, `select`, `check`, `uncheck`, `assert_text`, `assert_visible`, `assert_url`, `wait`, `screenshot`, `hover`. Never invent other values (such as `assert_not_visible`, `press`, `clear`, or `submit`).
3. Optimize JSON compactness without omitting fields or dropping coverage: keep string values concise (<= 15 words), set `steps[].description` to `null` only explicitly as `"description": null` when `title` is self-explanatory, and use `[]` when no preconditions or selectors apply.
4. Selector priority (CRITICAL — NEVER invent or guess `data-testid` values):
   - Prefer selectors strictly in this order:
     (1) Explicit `data-testid` attributes confirmed in the provided DOM inventory (`[data-testid="..."]`);
     (2) Accessible roles and names (`role=link[name="..."]`, `role=button[name="..."]`, `role=textbox[name="..."]`);
     (3) Labels and placeholders (`[aria-label="..."]`, `[placeholder="..."]`);
     (4) Stable `#id` attributes;
     (5) Grounded CSS selectors (`a[href^="/category/"]`, `input[type="search"]`).
   - NEVER fabricate unverified `data-testid` selectors like `[data-testid='category-link-1']` or `[data-testid='search-input']` when they are absent from the DOM inventory.
   - Prefer unique selectors matching a single element; if a DOM inventory entry shows `matches > 1` (e.g. product cards), append ` >> nth=0` (`[data-testid="product-card"] >> nth=0`) or target a unique container.
   - For `<select>` steps (`action_type: "select"`), ALWAYS use an exact enabled option `value` (NOT the human `label`) listed under `FORM <select> CONTROLS`, and include a meaningful follow-up assertion (e.g., `assert_url` matching the updated sort/filter query param or asserting updated sorted product order/visibility).
   - For `assert_url`, `steps[].assertion` MUST be an exact URL path/regex substring (e.g. `"/category/electronics"`, `"/products"`, `"http://localhost:5175/"`), NEVER English prose like `"url contains ..."` or `"url is correct"`.
   - Make independent scenarios self-contained (`navigate` to the target URL or route at the start of a scenario when needed).
5. Set `"is_sensitive": true` for passwords or payment fields.
6. Return ONLY one complete, valid raw JSON object with no incomplete objects, no trailing JSON, no markdown fences, and no extra prose."""

_PLAN_USER_TEMPLATE = """Target URL: {target_url}
Framework: {framework}

User requirements:
{requirements}

Additional context:
{context}

Return a single JSON object matching this exact schema (populate one item in `test_cases` per requirement above and set `total_test_cases` to the exact count):
{{
  "name": "descriptive test plan title",
  "total_test_cases": 2,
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
      "title": "Fill customer email input",
      "test_case_id": "TC-001",
      "description": "Enter valid customer email on login form",
      "action_type": "fill",
      "selector": "[data-testid='login-email']",
      "value": "customer@example.com",
      "assertion": null,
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


def _is_daily_quota_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        marker in msg
        for marker in (
            "generaterequestsperday",
            "requestsperday",
            "perday",
            "per day",
            "daily",
        )
    )


def _is_service_unavailable_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    cls_name = type(exc).__name__.lower()
    return (
        "serviceunavailable" in cls_name
        or "503" in msg
        or "high demand" in msg
        or "currently unavailable" in msg
    )


def _is_timeout_error(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return True
    msg = str(exc).lower()
    cls_name = type(exc).__name__.lower()
    return (
        "deadlineexceeded" in cls_name
        or "deadline" in msg
        or "504" in msg
        or "timed out" in msg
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


_GROQ_STRICT_SCHEMA_MODELS = {
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "meta-llama/llama-4-maverick-17b-128e-instruct",
    "moonshotai/kimi-k2-instruct",
    "moonshotai/kimi-k2-instruct-0905",
}

_GROQ_TEST_PLAN_JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "total_test_cases": {
            "type": "integer",
            "description": "Unquoted JSON integer matching length of test_cases (never a quoted string)",
        },
        "test_cases": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "category": {"type": "string"},
                    "priority": {
                        "type": "string",
                        "description": "critical | high | medium | low",
                    },
                    "test_type": {
                        "type": "string",
                        "description": "UI | API | authentication | security | database",
                    },
                    "preconditions": {"type": "array", "items": {"type": "string"}},
                    "steps": {"type": "array", "items": {"type": "string"}},
                    "expected_result": {"type": "string"},
                    "selectors": {"type": "array", "items": {"type": "string"}},
                    "execution_metadata": {
                        "type": "object",
                        "properties": {
                            "estimated_duration_s": {
                                "type": ["integer", "null"],
                                "description": "Unquoted JSON integer seconds or null (never a quoted string)",
                            },
                            "requires_auth": {"type": ["boolean", "null"]},
                        },
                        "required": ["estimated_duration_s", "requires_auth"],
                        "additionalProperties": False,
                    },
                },
                "required": [
                    "id",
                    "name",
                    "description",
                    "category",
                    "priority",
                    "test_type",
                    "preconditions",
                    "steps",
                    "expected_result",
                    "selectors",
                    "execution_metadata",
                ],
                "additionalProperties": False,
            },
        },
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "order": {
                        "type": "integer",
                        "description": "Mandatory 1-based unquoted JSON integer step index (e.g. 1, 2, 60); NEVER a quoted string",
                    },
                    "title": {
                        "type": "string",
                        "description": "Mandatory concise non-empty title required on every step",
                    },
                    "test_case_id": {"type": ["string", "null"]},
                    "description": {"type": ["string", "null"]},
                    "action_type": {
                        "type": "string",
                        "description": "Strictly one of: navigate, click, fill, select, check, uncheck, assert_text, assert_visible, assert_url, wait, screenshot, hover",
                    },
                    "selector": {"type": ["string", "null"]},
                    "value": {"type": ["string", "null"]},
                    "assertion": {"type": ["string", "null"]},
                    "timeout_ms": {
                        "type": "integer",
                        "description": "Unquoted JSON integer timeout in ms (e.g. 30000); NEVER a quoted string",
                    },
                    "retry_count": {
                        "type": "integer",
                        "description": "Unquoted JSON integer retry count (e.g. 2); NEVER a quoted string",
                    },
                    "is_sensitive": {"type": "boolean"},
                },
                "required": [
                    "order",
                    "title",
                    "test_case_id",
                    "description",
                    "action_type",
                    "selector",
                    "value",
                    "assertion",
                    "timeout_ms",
                    "retry_count",
                    "is_sensitive",
                ],
                "additionalProperties": False,
            },
        },
        "assumptions": {"type": "array", "items": {"type": "string"}},
        "warnings": {"type": "array", "items": {"type": "string"}},
        "execution_metadata": {
            "type": "object",
            "properties": {
                "coverage_areas": {"type": "array", "items": {"type": "string"}},
                "parallelizable": {"type": "boolean"},
            },
            "required": ["coverage_areas", "parallelizable"],
            "additionalProperties": False,
        },
    },
    "required": [
        "name",
        "total_test_cases",
        "test_cases",
        "steps",
        "assumptions",
        "warnings",
        "execution_metadata",
    ],
    "additionalProperties": False,
}

_GROQ_SELECTOR_SUGGESTIONS_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "suggestions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "selector": {"type": "string"},
                    "strategy": {
                        "type": "string",
                        "enum": ["role", "label", "text", "attribute", "css"],
                    },
                    "confidence": {"type": "number"},
                    "reasoning": {"type": "string"},
                },
                "required": ["selector", "strategy", "confidence", "reasoning"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["suggestions"],
    "additionalProperties": False,
}


def _groq_supports_strict_json_schema(model_name: str) -> bool:
    return (model_name or "").strip().lower() in _GROQ_STRICT_SCHEMA_MODELS


def _extract_failed_node_preview(failed_str: str, err_msg: str) -> Optional[str]:
    """Locate the specific failing JSON element referenced by Groq's pointer (e.g. /steps/59/order)."""
    m = re.search(r"jsonschema:\s*'(/steps/(\d+)(?:/[^']*)?)'", err_msg or "")
    if not m:
        return None
    try:
        step_idx = int(m.group(2))
        parsed = json.loads(failed_str)
        steps = parsed.get("steps") if isinstance(parsed, dict) else None
        if isinstance(steps, list) and 0 <= step_idx < len(steps):
            return json.dumps(steps[step_idx])[:400]
    except Exception:
        pass
    return None


def _extract_groq_error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
        if isinstance(payload, dict):
            err = payload.get("error")
            if isinstance(err, dict):
                msg_str = str(err.get("message") or err.get("code") or payload)
                failed_gen = err.get("failed_generation")
                if failed_gen:
                    failed_str = str(failed_gen)
                    log.warning(
                        "ai_service.groq_failed_generation",
                        status_code=response.status_code,
                        failed_generation_chars=len(failed_str),
                        failed_node_preview=_extract_failed_node_preview(failed_str, msg_str),
                        failed_generation_tail=failed_str[-500:],
                    )
                return msg_str
            if err:
                return str(err)
            if payload.get("detail"):
                return str(payload["detail"])
    except Exception:
        pass
    return (response.text or f"HTTP {response.status_code}").strip()[:500]


def _extract_groq_retry_after(response: httpx.Response, error_text: str) -> Optional[int]:
    header_val = response.headers.get("Retry-After")
    if header_val:
        try:
            return max(1, int(math.ceil(float(header_val.strip()))))
        except ValueError:
            pass
    return _extract_retry_delay_seconds(Exception(error_text))


# ---------------------------------------------------------------------------
# Direct single-call Groq client (OpenAI-compatible Chat Completions)
# ---------------------------------------------------------------------------

async def _execute_groq_generation(
    model_name: str,
    prompt: str,
    system_prompt: str,
    *,
    json_mode: bool = True,
    response_schema: Optional[Dict[str, Any]] = None,
    schema_name: str = "testsphere_output",
) -> str:
    """
    Execute a single outbound Groq Chat Completions request via `httpx`.
    Uses strict JSON Schema (`response_format.type="json_schema", strict=True`)
    when supported by the configured Groq model, otherwise `json_object`.
    """
    api_key = (settings.GROQ_API_KEY or "").strip()
    if not api_key:
        raise AIConfigurationError(
            "GROQ_API_KEY is not configured. Please set GROQ_API_KEY in backend/.env."
        )

    base_url = (settings.GROQ_BASE_URL or "https://api.groq.com/openai/v1").strip().rstrip("/")
    endpoint = f"{base_url}/chat/completions"
    timeout_seconds = max(1, int(getattr(settings, "GROQ_TIMEOUT_SECONDS", 120) or 120))

    payload: Dict[str, Any] = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
        "max_completion_tokens": 65536,
    }

    if json_mode:
        if response_schema is not None and _groq_supports_strict_json_schema(model_name):
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "strict": True,
                    "schema": response_schema,
                },
            }
        else:
            payload["response_format"] = {"type": "json_object"}

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    schema_tokens = estimate_tokens(json.dumps(response_schema)) if response_schema else 0
    est_input_tokens = estimate_tokens(system_prompt) + estimate_tokens(prompt) + schema_tokens + 80

    _metrics.outbound_requests += 1
    _metrics.last_provider = "groq"
    _metrics.last_model = model_name
    _metrics.last_estimated_input_tokens = est_input_tokens
    _metrics.last_prompt_tokens = None
    _metrics.last_completion_tokens = None
    _metrics.last_total_tokens = None

    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        response = await client.post(endpoint, headers=headers, json=payload)

    if response.status_code in (401, 403):
        err_msg = _extract_groq_error_message(response)
        raise AIAuthenticationError(
            f"Groq authentication failed (HTTP {response.status_code}) for model '{model_name}': {err_msg}. "
            "Check GROQ_API_KEY in backend/.env."
        )

    if response.status_code == 429:
        err_msg = _extract_groq_error_message(response)
        fake_exc = Exception(err_msg)
        retry_after = _extract_groq_retry_after(response, err_msg)
        daily_quota = _is_daily_quota_error(fake_exc)
        if daily_quota:
            wait_hint = (
                f" Daily request limit reached. Please wait ~{retry_after} seconds or retry after your daily quota resets."
                if retry_after
                else " Daily request limit reached. Please retry after your daily Groq quota resets."
            )
            raise AIQuotaExceededError(
                f"Groq daily quota exceeded (HTTP 429) for model '{model_name}'.{wait_hint}",
                retry_after_seconds=retry_after,
                is_daily_quota=True,
            )
        wait_hint = (
            f" Please wait ~{retry_after} seconds before trying again."
            if retry_after
            else " Please wait before submitting another generation request."
        )
        raise AIQuotaExceededError(
            f"Groq rate limit exceeded (HTTP 429) for model '{model_name}'.{wait_hint}",
            retry_after_seconds=retry_after,
            is_daily_quota=False,
        )

    if response.status_code == 503:
        err_msg = _extract_groq_error_message(response)
        raise AIServiceUnavailableError(
            f"Groq service temporarily unavailable (HTTP 503) for model '{model_name}': {err_msg}. "
            "Please try again shortly."
        )

    if response.status_code in (408, 504):
        err_msg = _extract_groq_error_message(response)
        raise AITimeoutError(
            f"Groq gateway timed out (HTTP {response.status_code}) for model '{model_name}': {err_msg}. "
            "Try narrowing your prompt or increasing GROQ_TIMEOUT_SECONDS."
        )

    if response.status_code == 404:
        err_msg = _extract_groq_error_message(response)
        raise AIConfigurationError(
            f"Groq model '{model_name}' not found (HTTP 404): {err_msg}. Check GROQ_MODEL in backend/.env."
        )

    if response.status_code == 400:
        err_msg = _extract_groq_error_message(response)
        if "json_validate_failed" in err_msg.lower() or "schema" in err_msg.lower():
            raise AIResponseFormatError(
                f"Groq ({model_name}) failed JSON schema generation (HTTP 400): {err_msg}"
            )
        raise AIConfigurationError(
            f"Groq rejected the request (HTTP 400) for model '{model_name}': {err_msg}"
        )

    if response.status_code == 413:
        err_msg = _extract_groq_error_message(response)
        raise AIConnectivityError(
            f"Groq request exceeded token/payload limit (HTTP 413) for model '{model_name}': {err_msg}. "
            "Reduce context or requirement size and retry."
        )

    if not response.is_success:
        err_msg = _extract_groq_error_message(response)
        raise AIConnectivityError(
            f"Groq API request failed (HTTP {response.status_code}) for model '{model_name}': {err_msg}"
        )

    try:
        body = response.json()
    except ValueError as exc:
        raise AIResponseFormatError(
            f"Groq ({model_name}) returned non-JSON HTTP response: {exc}"
        ) from exc

    usage = body.get("usage")
    if isinstance(usage, dict):
        if usage.get("prompt_tokens") is not None:
            _metrics.last_prompt_tokens = int(usage["prompt_tokens"])
        if usage.get("completion_tokens") is not None:
            _metrics.last_completion_tokens = int(usage["completion_tokens"])
        if usage.get("total_tokens") is not None:
            _metrics.last_total_tokens = int(usage["total_tokens"])

    choices = body.get("choices") or []
    if not choices or not isinstance(choices, list):
        raise AIResponseFormatError(
            f"Groq ({model_name}) returned an empty choices list."
        )

    choice = choices[0] or {}
    finish_reason = str(choice.get("finish_reason") or "").strip().lower()
    if finish_reason == "length":
        raise AIResponseFormatError(
            f"Groq ({model_name}) output exceeded max_completion_tokens limit before completing the JSON test plan. "
            "Split very large requirements into smaller batches rather than generating truncated plans."
        )

    message = choice.get("message") or {}
    content = message.get("content")
    if content is None or not str(content).strip():
        raise AIResponseFormatError(
            f"Groq ({model_name}) returned empty message content."
        )
    return str(content)


async def _invoke_groq(
    prompt: str,
    system_prompt: str,
    *,
    json_mode: bool = True,
    response_schema: Optional[Dict[str, Any]] = None,
    schema_name: str = "testsphere_output",
) -> tuple[str, str]:
    """
    Invoke the configured Groq model with strictly ONE outbound Chat Completions request.
    Never retries failed requests or switches providers/models.
    Returns (response_text, model_used).
    """
    if not (settings.GROQ_API_KEY or "").strip():
        raise AIConfigurationError(
            "GROQ_API_KEY is not configured. Please set GROQ_API_KEY in backend/.env."
        )

    model_name = (settings.GROQ_MODEL or "openai/gpt-oss-120b").strip()
    t0 = time.monotonic()
    log.info(
        "ai_service.request_started",
        provider="groq",
        model=model_name,
        estimated_input_tokens=estimate_tokens(system_prompt) + estimate_tokens(prompt) + (estimate_tokens(json.dumps(response_schema)) if response_schema else 0) + 80,
    )

    try:
        raw = await _execute_groq_generation(
            model_name=model_name,
            prompt=prompt,
            system_prompt=system_prompt,
            json_mode=json_mode,
            response_schema=response_schema,
            schema_name=schema_name,
        )
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        _metrics.last_elapsed_ms = elapsed_ms
        log.info(
            "ai_service.request_succeeded",
            provider="groq",
            model=model_name,
            elapsed_ms=elapsed_ms,
            response_chars=len(raw),
            outbound_requests=_metrics.outbound_requests,
            estimated_input_tokens=_metrics.last_estimated_input_tokens,
            prompt_tokens=_metrics.last_prompt_tokens,
            completion_tokens=_metrics.last_completion_tokens,
            total_tokens=_metrics.last_total_tokens,
        )
        return raw, model_name
    except (
        AIConfigurationError,
        AIQuotaExceededError,
        AIServiceUnavailableError,
        AITimeoutError,
        AIResponseFormatError,
        AIConnectivityError,
    ) as exc:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        _metrics.last_elapsed_ms = elapsed_ms
        log.error(
            "ai_service.api_error",
            provider="groq",
            model=model_name,
            elapsed_ms=elapsed_ms,
            error_type=type(exc).__name__,
            error=str(exc),
        )
        raise
    except (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException) as exc:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        _metrics.last_elapsed_ms = elapsed_ms
        log.error(
            "ai_service.api_error",
            provider="groq",
            model=model_name,
            elapsed_ms=elapsed_ms,
            error_type=type(exc).__name__,
            error=str(exc),
        )
        raise AITimeoutError(
            f"Groq request timed out (HTTP 504) for model '{model_name}' after {elapsed_ms}ms. "
            "Try shortening your prompt or increasing GROQ_TIMEOUT_SECONDS."
        ) from exc
    except Exception as exc:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        _metrics.last_elapsed_ms = elapsed_ms
        log.error(
            "ai_service.api_error",
            provider="groq",
            model=model_name,
            elapsed_ms=elapsed_ms,
            error_type=type(exc).__name__,
            error=str(exc),
        )
        raise AIConnectivityError(
            f"Groq API request failed ({type(exc).__name__}): {exc}"
        ) from exc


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
    _metrics.last_provider = "gemini"
    _metrics.last_model = model_name

    timeout_seconds = max(1, int(getattr(settings, "GEMINI_TIMEOUT_SECONDS", 120) or 120))
    response = await model.generate_content_async(
        prompt,
        request_options={"retry": None, "timeout": timeout_seconds},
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
    if not (settings.GOOGLE_API_KEY or "").strip():
        raise AIConfigurationError(
            "GOOGLE_API_KEY is not configured. Please set GOOGLE_API_KEY in backend/.env."
        )

    model_name = _normalize_model_name(settings.GEMINI_MODEL)
    t0 = time.monotonic()
    log.info("ai_service.request_started", provider="gemini", model=model_name)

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
            provider="gemini",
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
            provider="gemini",
            model=model_name,
            elapsed_ms=elapsed_ms,
            error_type=type(exc).__name__,
            error=str(exc),
        )
        if _is_quota_error(exc):
            retry_after = _extract_retry_delay_seconds(exc)
            daily_quota = _is_daily_quota_error(exc)
            if daily_quota:
                wait_hint = (
                    f" Daily free-tier request limit reached. Please wait ~{retry_after} seconds or retry after your daily quota resets."
                    if retry_after
                    else " Daily free-tier request limit reached. Please retry after your daily Gemini quota resets or reduce request frequency."
                )
                raise AIQuotaExceededError(
                    f"Gemini daily quota exceeded (HTTP 429) for model '{model_name}'.{wait_hint}",
                    retry_after_seconds=retry_after,
                    is_daily_quota=True,
                ) from exc
            wait_hint = (
                f" Please wait ~{retry_after} seconds before trying again."
                if retry_after
                else " Please wait before submitting another generation request."
            )
            raise AIQuotaExceededError(
                f"Gemini quota exceeded (HTTP 429) for model '{model_name}'.{wait_hint}",
                retry_after_seconds=retry_after,
                is_daily_quota=False,
            ) from exc
        if _is_service_unavailable_error(exc):
            raise AIServiceUnavailableError(
                f"Google Gemini service temporarily unavailable (HTTP 503) for model '{model_name}'. "
                "Upstream servers are experiencing high demand — please try again shortly."
            ) from exc
        if _is_timeout_error(exc):
            raise AITimeoutError(
                f"Google Gemini request timed out (HTTP 504) for model '{model_name}' after {elapsed_ms}ms. "
                "Try shortening your prompt or increasing GEMINI_TIMEOUT_SECONDS."
            ) from exc
        if _is_auth_or_model_error(exc):
            raise AIAuthenticationError(
                f"Gemini configuration or model error for '{model_name}' ({type(exc).__name__}): {exc}"
            ) from exc
        raise AIConnectivityError(
            f"Google Gemini API request failed ({type(exc).__name__}): {exc}"
        ) from exc


async def _invoke_ai(
    prompt: str,
    system_prompt: str,
    *,
    json_mode: bool = True,
    response_schema: Optional[Dict[str, Any]] = None,
    schema_name: str = "testsphere_output",
) -> tuple[str, str, str]:
    """
    Dispatch exactly ONE outbound AI generation request to the configured AI_PROVIDER
    ('groq' by default, or 'gemini' when manually selected). Never switches providers automatically.
    Returns (response_text, model_used, provider_used).
    """
    provider = settings.ACTIVE_AI_PROVIDER
    if provider == "groq":
        raw, model_used = await _invoke_groq(
            prompt,
            system_prompt=system_prompt,
            json_mode=json_mode,
            response_schema=response_schema,
            schema_name=schema_name,
        )
        return raw, model_used, "groq"
    if provider == "gemini":
        if json_mode:
            raw, model_used = await _invoke_gemini(prompt, system_prompt=system_prompt)
        else:
            raw, model_used = await _invoke_gemini(prompt, system_prompt=system_prompt, json_mode=False)
        return raw, model_used, "gemini"
    raise AIConfigurationError(
        f"Unsupported AI_PROVIDER '{settings.AI_PROVIDER}'. Valid providers are 'groq' and 'gemini'."
    )


# ---------------------------------------------------------------------------
# Emergency demo fallback (ONLY when DEMO_MODE=true)
# ---------------------------------------------------------------------------

def _demo_plan(
    requirements: str,
    target_url: str,
    reason: Optional[str] = None,
    provider: Optional[str] = None,
) -> AITestPlan:
    """Return an explicitly labeled emergency demo smoke-test plan (only when DEMO_MODE=true)."""
    url = (target_url or "").strip()
    nav_url = url if url else "http://localhost:3000"
    active_provider = (provider or settings.ACTIVE_AI_PROVIDER or "groq").strip().lower()
    key_var = "GOOGLE_API_KEY" if active_provider == "gemini" else "GROQ_API_KEY"
    reason_note = reason or f"DEMO_MODE is enabled or {key_var} is not configured."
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
            f"Ensure {key_var} is valid and DEMO_MODE=false to generate dynamic AI test plans.",
        ],
        execution_metadata={"is_fallback": True, "api_calls_made": 0, "provider_used": "demo_fallback"},
        is_fallback=True,
    )


# ---------------------------------------------------------------------------
# Main test plan synthesis entrypoint (1 outbound AI request total)
# ---------------------------------------------------------------------------

async def generate_test_plan(
    requirements: str,
    target_url: Optional[str],
    framework: Optional[str] = None,
    context: Optional[str] = None,
    plan_name: Optional[str] = None,
) -> AITestPlan:
    """Generate a complete AI test plan from requirements in ONE outbound AI API request."""
    provider = settings.ACTIVE_AI_PROVIDER
    if provider not in ("groq", "gemini"):
        raise AIConfigurationError(
            f"Unsupported AI_PROVIDER '{settings.AI_PROVIDER}'. Valid providers are 'groq' and 'gemini'."
        )

    if not settings.AI_AVAILABLE:
        key_var = "GOOGLE_API_KEY" if provider == "gemini" else "GROQ_API_KEY"
        provider_label = "Google Gemini" if provider == "gemini" else "Groq"
        log.warning("ai_service.missing_api_key", provider=provider, demo_mode=settings.DEMO_MODE)
        if settings.DEMO_MODE:
            plan = _demo_plan(
                requirements,
                target_url or "",
                reason=f"{key_var} is not configured (DEMO_MODE=true).",
                provider=provider,
            )
            if plan_name:
                plan.name = f"[DEMO FALLBACK] {plan_name}"
            return plan
        raise AIConfigurationError(
            f"{provider_label} API key ({key_var}) is not configured. "
            f"Set {key_var} in backend/.env to generate AI test plans."
        )

    prompt = _PLAN_USER_TEMPLATE.format(
        target_url=target_url or "unknown",
        framework=framework or "unknown",
        requirements=requirements,
        context=context or "No additional context provided.",
    )

    try:
        raw, model_used, provider_used = await _invoke_ai(
            prompt,
            system_prompt=_PLAN_SYSTEM_PROMPT,
            json_mode=True,
            response_schema=_GROQ_TEST_PLAN_JSON_SCHEMA,
            schema_name="testsphere_test_plan",
        )
    except (AIConfigurationError, AIQuotaExceededError):
        raise
    except AIConnectivityError as exc:
        if settings.DEMO_MODE:
            log.warning("ai_service.connectivity_failed_demo_fallback", provider=provider, error=str(exc))
            plan = _demo_plan(requirements, target_url or "", reason=str(exc), provider=provider)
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
                log.error(
                    "ai_service.json_parse_error",
                    provider=provider_used,
                    model=model_used,
                    error=str(exc),
                    raw_preview=raw[:500],
                )
                raise AIResponseFormatError(
                    f"{provider_used.title()} ({model_used}) returned invalid JSON: {exc}"
                ) from exc
        else:
            log.error(
                "ai_service.json_parse_error",
                provider=provider_used,
                model=model_used,
                error=str(exc),
                raw_preview=raw[:500],
            )
            raise AIResponseFormatError(
                f"{provider_used.title()} ({model_used}) returned non-JSON output: {exc}"
            ) from exc

    try:
        plan = AITestPlan.model_validate(data)
    except ValidationError as exc:
        log.error(
            "ai_service.schema_validation_error",
            provider=provider_used,
            model=model_used,
            error=str(exc),
            data_preview=str(data)[:500],
        )
        raise AIResponseFormatError(
            f"{provider_used.title()} ({model_used}) response did not match test plan schema: {exc}"
        ) from exc

    plan.is_fallback = False
    if plan_name:
        plan.name = plan_name

    plan.execution_metadata = {
        **(plan.execution_metadata or {}),
        "provider_used": provider_used,
        "model_used": model_used,
        "api_calls_made": 1,
        "total_test_cases": plan.total_test_cases,
        "total_steps": len(plan.steps),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    if _metrics.last_estimated_input_tokens is not None:
        plan.execution_metadata["estimated_input_tokens"] = _metrics.last_estimated_input_tokens
    if _metrics.last_prompt_tokens is not None or _metrics.last_total_tokens is not None:
        plan.execution_metadata["provider_usage"] = {
            "prompt_tokens": _metrics.last_prompt_tokens,
            "completion_tokens": _metrics.last_completion_tokens,
            "total_tokens": _metrics.last_total_tokens,
        }

    log.info(
        "ai_service.plan_generated",
        provider=provider_used,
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
        key_var = "GOOGLE_API_KEY" if settings.ACTIVE_AI_PROVIDER == "gemini" else "GROQ_API_KEY"
        return f"Step '{step_title}' failed with: {error_message}. Configure {key_var} for AI-powered root-cause analysis."

    prompt = f"""A Playwright test step failed. Provide a concise (2-3 sentence) root-cause explanation and prioritised fix suggestions.

Step: {step_title}
Action: {action_type}
Selector: {selector or 'N/A'}
Error: {error_message}
Console errors: {json.dumps(console_errors or [])}

Classify the failure as one of: LOCATOR_FAILURE | ASSERTION_FAILURE | NETWORK_ERROR | TIMEOUT | APP_ERROR | ENVIRONMENT_ERROR
Then explain the most likely cause and suggest 1-3 specific fixes."""

    try:
        response, _, _ = await _invoke_ai(prompt, system_prompt=_EXPLAIN_SYSTEM_PROMPT, json_mode=False)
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

Return JSON object:
{{
  "suggestions": [
    {{"selector": "...", "strategy": "role|label|text|attribute|css", "confidence": 0.9, "reasoning": "..."}}
  ]
}}
Return ONLY valid JSON."""

    try:
        raw, _, _ = await _invoke_ai(
            prompt,
            system_prompt=_SELECTOR_SYSTEM_PROMPT,
            json_mode=True,
            response_schema=_GROQ_SELECTOR_SUGGESTIONS_SCHEMA,
            schema_name="testsphere_selector_suggestions",
        )
        cleaned = _clean_json_text(raw)
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            suggestions = parsed.get("suggestions", [])
            return suggestions if isinstance(suggestions, list) else []
        return parsed if isinstance(parsed, list) else []
    except Exception as exc:
        log.warning("ai_service.selector_suggestion_error", error=str(exc))
        return []

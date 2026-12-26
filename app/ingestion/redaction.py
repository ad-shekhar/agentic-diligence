"""
Pre-Redaction Cryptographic Anchor & Deterministic PII/Secret Redaction (Step 5).

Security invariant:
1. Always compute `raw_payload_sha256` on exact raw incoming bytes BEFORE parsing or redaction.
2. Strip secrets, credentials, tokens, and PII AFTER hashing and BEFORE DB persistence or logging.
3. Never echo raw secrets or PII in redaction summaries, error messages, or logs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import re
from typing import Any, Dict, List, Optional, Tuple

# Keys whose exact values must stay untouched to preserve OTel topology & timestamps.
PRESERVED_STRUCTURAL_KEYS = frozenset(
    {
        "id",
        "trace_id",
        "traceId",
        "span_id",
        "spanId",
        "parent_span_id",
        "parentSpanId",
        "start_time",
        "end_time",
        "startTime",
        "endTime",
        "startTimeUnixNano",
        "endTimeUnixNano",
        "duration_ms",
        "span_kind",
        "kind",
        "status_code",
        "cost_status",
        "normalization_version",
        "org_id",
        "company_id",
        "project_id",
        "gen_ai.system",
        "gen_ai.provider.name",
        "gen_ai.request.model",
        "gen_ai.response.model",
        "gen_ai.operation.name",
    }
)

# Sensitive JSON / attribute keys (checked case-insensitively with word boundaries/substrings).
_API_KEY_FIELD_PATTERNS = (
    "api_key",
    "apikey",
    "x-api-key",
    "x_api_key",
    "access_key",
)
_SECRET_KEY_FIELD_PATTERNS = (
    "password",
    "passwd",
    "secret",
    "client_secret",
    "private_key",
    "access_token",
    "refresh_token",
    "auth_token",
    "session_token",
    "id_token",
    "authorization",
    "jwt",
)
_PII_KEY_CATEGORY_MAP = (
    ("credit_card", "credit_card"),
    ("card_number", "credit_card"),
    ("ssn", "ssn"),
    ("social_security", "ssn"),
)

# Regex patterns for inline values inside free text, URLs, prompts, outputs, and attributes.
_RE_BEARER = re.compile(r"\bBearer\s+[A-Za-z0-9\-._~+/]{8,}=*", re.IGNORECASE)
_RE_API_KEY = re.compile(
    r"\b(?:sk-(?:proj-|ant-)?[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|xox[baprs]-[0-9A-Za-z-]{10,}|agd_live_[0-9a-fA-F]{16,})"
)
_RE_SSN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
_RE_CREDIT_CARD = re.compile(r"(?<!\d)(?:\d{4}[-\s]?){3}\d{4}(?!\d)")
_RE_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_RE_PHONE = re.compile(
    r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)"
)


def compute_raw_payload_sha256(raw_bytes: bytes) -> str:
    """Computes SHA-256 hex digest over exact raw incoming payload bytes."""
    return hashlib.sha256(raw_bytes).hexdigest()


@dataclass
class RedactionSummary:
    """Non-sensitive metadata describing PII/secret redactions performed."""

    redacted_field_count: int = 0
    redaction_categories: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "redacted_field_count": self.redacted_field_count,
            "redaction_categories": list(self.redaction_categories),
        }


def _passes_luhn(digits_only: str) -> bool:
    if len(digits_only) != 16 or not digits_only.isdigit():
        return False
    total = 0
    reverse = digits_only[::-1]
    for idx, ch in enumerate(reverse):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _classify_sensitive_key(key_hint: Optional[str]) -> Optional[str]:
    if not key_hint or not isinstance(key_hint, str):
        return None
    normalized = key_hint.strip().lower()
    if normalized in PRESERVED_STRUCTURAL_KEYS:
        return None
    # Split dotted OTel paths like `http.request.header.authorization`
    parts = [p for p in re.split(r"[.\[\]/]+", normalized) if p]
    candidates = [normalized, *parts]

    for cand in candidates:
        for pat in _API_KEY_FIELD_PATTERNS:
            if pat in cand:
                return "api_key"
        for pat in _SECRET_KEY_FIELD_PATTERNS:
            if pat in cand:
                return "secret_key"
        for pat, cat in _PII_KEY_CATEGORY_MAP:
            if pat == cand or cand.endswith(f"_{pat}") or cand == pat:
                return cat
    return None


def redact_string(text: str, category_counts: Dict[str, int]) -> str:
    """Redacts inline secrets and PII within an arbitrary string without echoing sensitive text."""
    if not text or text.startswith("[REDACTED:"):
        return text

    result = text

    def _sub(pattern: re.Pattern[str], replacement: str, category: str, val: str) -> str:
        matches = 0

        def _repl(_m: re.Match[str]) -> str:
            nonlocal matches
            matches += 1
            return replacement

        out = pattern.sub(_repl, val)
        if matches:
            category_counts[category] = category_counts.get(category, 0) + matches
        return out

    # Ordered from highest specificity credential tokens to general PII
    result = _sub(_RE_BEARER, "Bearer [REDACTED:bearer_token]", "bearer_token", result)
    result = _sub(_RE_API_KEY, "[REDACTED:api_key]", "api_key", result)
    result = _sub(_RE_SSN, "[REDACTED:ssn]", "ssn", result)

    # Validate credit cards via Luhn check so arbitrary 16-digit IDs aren't altered
    def _cc_repl(match: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", match.group(0))
        if _passes_luhn(digits):
            category_counts["credit_card"] = category_counts.get("credit_card", 0) + 1
            return "[REDACTED:credit_card]"
        return match.group(0)

    result = _RE_CREDIT_CARD.sub(_cc_repl, result)
    result = _sub(_RE_EMAIL, "[REDACTED:email]", "email", result)
    result = _sub(_RE_PHONE, "[REDACTED:phone]", "phone", result)
    return result


def _redact_otlp_attr_value(
    val_obj: Any,
    sensitive_cat: str,
    category_counts: Dict[str, int],
) -> Any:
    """Redacts OTLP typed attribute wrapper e.g. {'stringValue': '...'}."""
    if isinstance(val_obj, dict):
        out: Dict[str, Any] = {}
        for vk, vv in val_obj.items():
            if vk == "stringValue":
                eff_cat = "bearer_token" if (isinstance(vv, str) and _RE_BEARER.search(vv)) else sensitive_cat
                out[vk] = f"[REDACTED:{eff_cat}]"
                category_counts[eff_cat] = category_counts.get(eff_cat, 0) + 1
            elif vk == "arrayValue" and isinstance(vv, dict):
                vals = vv.get("values", [])
                out[vk] = {
                    **vv,
                    "values": [_redact_otlp_attr_value(item, sensitive_cat, category_counts) for item in vals],
                }
            elif vv is not None:
                out[vk] = f"[REDACTED:{sensitive_cat}]"
                category_counts[sensitive_cat] = category_counts.get(sensitive_cat, 0) + 1
            else:
                out[vk] = None
        return out
    if val_obj is None:
        return None
    category_counts[sensitive_cat] = category_counts.get(sensitive_cat, 0) + 1
    return f"[REDACTED:{sensitive_cat}]"


def _walk_and_redact(node: Any, category_counts: Dict[str, int], key_hint: Optional[str] = None) -> Any:
    if isinstance(node, dict):
        # Detect OTLP KeyValue shape: {"key": "...", "value": {"stringValue": "..."}}
        if "key" in node and "value" in node and len(node) == 2 and isinstance(node.get("key"), str):
            attr_key = node["key"]
            sensitive_cat = _classify_sensitive_key(attr_key)
            if sensitive_cat:
                return {
                    "key": attr_key,
                    "value": _redact_otlp_attr_value(node["value"], sensitive_cat, category_counts),
                }
            return {
                "key": attr_key,
                "value": _walk_and_redact(node["value"], category_counts, key_hint=attr_key),
            }

        out: Dict[str, Any] = {}
        for k, v in node.items():
            if k in PRESERVED_STRUCTURAL_KEYS:
                out[k] = v
                continue
            sensitive_cat = _classify_sensitive_key(str(k))
            if sensitive_cat and v is not None and not isinstance(v, (dict, list)):
                eff_cat = "bearer_token" if (isinstance(v, str) and _RE_BEARER.search(v)) else sensitive_cat
                out[k] = f"[REDACTED:{eff_cat}]"
                category_counts[eff_cat] = category_counts.get(eff_cat, 0) + 1
            else:
                out[k] = _walk_and_redact(v, category_counts, key_hint=str(k))
        return out

    if isinstance(node, list):
        return [_walk_and_redact(item, category_counts, key_hint=key_hint) for item in node]

    if isinstance(node, str):
        return redact_string(node, category_counts)

    return node


def redact_payload_dict(payload: Any) -> Tuple[Any, RedactionSummary]:
    """
    Returns a scrubbed copy of a parsed JSON payload along with RedactionSummary.
    Does not mutate caller's input dictionary.
    """
    counts: Dict[str, int] = {}
    scrubbed = _walk_and_redact(payload, counts)
    total = sum(counts.values())
    categories = sorted(k for k, v in counts.items() if v > 0)
    return scrubbed, RedactionSummary(redacted_field_count=total, redaction_categories=categories)


def redact_raw_json_bytes(
    raw_bytes: bytes,
    is_jsonl: bool = False,
) -> Tuple[bytes, str, RedactionSummary]:
    """
    1. Computes `raw_payload_sha256` on exact raw incoming bytes BEFORE any parsing/redaction.
    2. Parses JSON/JSONL and strips all secrets/PII.
    3. Re-encodes sanitized bytes + returns `(sanitized_bytes, raw_payload_sha256, summary)`.
    If `raw_bytes` is non-JSON (e.g. protobuf or malformed), returns original bytes untouched with empty summary
    while preserving the exact `raw_payload_sha256` for downstream failure provenance.
    """
    raw_sha256 = compute_raw_payload_sha256(raw_bytes)
    try:
        decoded = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return raw_bytes, raw_sha256, RedactionSummary()

    stripped = decoded.strip()
    if not stripped:
        return raw_bytes, raw_sha256, RedactionSummary()

    try:
        if is_jsonl or (
            "\n" in stripped and not stripped.startswith("{") and not stripped.startswith("[")
        ):
            spans_list = [json.loads(line.strip()) for line in decoded.splitlines() if line.strip()]
            scrubbed, summary = redact_payload_dict({"spans": spans_list})
            return json.dumps(scrubbed).encode("utf-8"), raw_sha256, summary

        parsed = json.loads(decoded)
        scrubbed, summary = redact_payload_dict(parsed)
        return json.dumps(scrubbed).encode("utf-8"), raw_sha256, summary
    except json.JSONDecodeError:
        return raw_bytes, raw_sha256, RedactionSummary()


def sanitize_for_logging(text: str) -> str:
    """Strips inline secrets/PII before emitting any error or log string."""
    if not text:
        return text
    return redact_string(str(text), {})

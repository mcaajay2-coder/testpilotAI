"""Secret redaction for logs, events, reports and LLM payloads.

Everything persisted or sent to an external model passes through here. Website
content is untrusted, so it is redacted too before it is sent to a provider.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

REDACTED = "[REDACTED]"

SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "session",
    "credential",
)

_PATTERNS = [
    (re.compile(r"(?i)(authorization\s*[:=]\s*)(bearer|basic)\s+[A-Za-z0-9._~+/=-]+"), r"\1" + REDACTED),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer " + REDACTED),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), REDACTED),
    (re.compile(r"\bnvapi-[A-Za-z0-9_-]{16,}"), REDACTED),
    (re.compile(r"\bgsk_[A-Za-z0-9]{16,}"), REDACTED),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"), REDACTED),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), REDACTED),
    # The value may not start with "{": {{SECRET_n}} placeholders must survive redaction.
    (re.compile(r"(?i)(password|passwd|pwd|secret|token|api[_-]?key)(\"?\s*[:=]\s*\"?)([^\s\"&,{}][^\s\"&,}]*)"),
     r"\1\2" + REDACTED),
]


# Secrets typed into a chat instruction, e.g. "password -- demopass" or "otp: 123456".
_SECRET_IN_TEXT = re.compile(
    r"(?i)\b(password|passwd|passcode|pwd|otp)\b(\s*(?:is\b|:|=|-{1,3}|—|–)\s*)(\"[^\"]+\"|'[^']+'|[^\s,;]+)"
)


def extract_secrets(text: str) -> tuple[str, dict[str, str]]:
    """Replace secrets in free text with {{SECRET_n}} placeholders.

    Returns the masked text and the placeholder -> value mapping. The mapping
    stays on the server: the model only ever sees the placeholders, and they are
    substituted back into the validated plan locally.
    """
    mapping: dict[str, str] = {}

    def repl(match: re.Match) -> str:
        raw = match.group(3).strip("\"'")
        raw = raw.rstrip(".")
        if not raw or raw.startswith("{{"):
            return match.group(0)
        key = "{{SECRET_%d}}" % (len(mapping) + 1)
        mapping[key] = raw
        return match.group(1) + match.group(2) + key

    return _SECRET_IN_TEXT.sub(repl, text), mapping


def mask_secrets(text: str | None) -> str | None:
    """Text safe to store or display: chat secrets and known credential patterns redacted."""
    if text is None:
        return None
    masked, mapping = extract_secrets(text)
    for key in mapping:
        masked = masked.replace(key, REDACTED)
    return redact_text(masked)


def fill_placeholders(value: Any, mapping: dict[str, str]) -> Any:
    """Substitute {{SECRET_n}} placeholders back into a plan value."""
    if not mapping:
        return value
    if isinstance(value, str):
        for key, secret in mapping.items():
            value = value.replace(key, secret)
        return value
    if isinstance(value, dict):
        return {k: fill_placeholders(v, mapping) for k, v in value.items()}
    if isinstance(value, list):
        return [fill_placeholders(v, mapping) for v in value]
    return value


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in SENSITIVE_KEY_PARTS)


def redact_text(text: str | None) -> str | None:
    if text is None:
        return None
    result = text
    for pattern, replacement in _PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def redact_url(url: str) -> str:
    """Remove credentials and sensitive query parameters from a URL."""
    parts = urlsplit(url)
    netloc = parts.hostname or ""
    if parts.port:
        netloc = f"{netloc}:{parts.port}"
    query = [
        (k, REDACTED if _is_sensitive_key(k) else v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
    ]
    # Fragments matter for single-page apps (#/login), but OAuth puts tokens there
    # (#access_token=...), so key=value fragments are redacted like a query.
    fragment = parts.fragment
    if "=" in fragment:
        pairs = parse_qsl(fragment, keep_blank_values=True)
        fragment = urlencode([(k, REDACTED if _is_sensitive_key(k) else v) for k, v in pairs])
    else:
        fragment = redact_text(fragment) or ""
    return urlunsplit((parts.scheme, netloc, parts.path, urlencode(query), fragment))


def redact_value(value: Any, key: str | None = None) -> Any:
    """Recursively redact a structure (dict/list/str)."""
    if key and _is_sensitive_key(key):
        return REDACTED
    if isinstance(value, dict):
        return {k: redact_value(v, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_value(v) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    return value

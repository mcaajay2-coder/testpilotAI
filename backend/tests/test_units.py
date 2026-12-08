"""Unit tests for pure logic: URL policy, redaction, action validation, plan validation, codegen."""

import pytest

from app.security.redaction import redact_text, redact_url, redact_value
from app.security.url_policy import URLPolicyError, check_url, host_allowed
from app.services.ai_planner import PlanInvalid, validate_plan
from app.testing.actions import requires_approval, validate_step


# ---------------------------------------------------------------- URL policy

@pytest.mark.parametrize("url", [
    "file:///etc/passwd",
    "ftp://example.com/x",
    "http://169.254.169.254/latest/meta-data/",
    "http://metadata.google.internal/computeMetadata/v1/",
    "http://[fd00:ec2::254]/",
    "http://100.100.100.200/",
])
def test_url_policy_blocks_unsafe_targets(url):
    with pytest.raises(URLPolicyError):
        check_url(url, resolve=False)


def test_url_policy_allows_public_and_private_when_enabled():
    assert check_url("https://example.com/path", resolve=False).host == "example.com"
    # ALLOW_PRIVATE_TARGETS=true in the test environment (see conftest)
    assert check_url("http://127.0.0.1:8001/", resolve=False).host == "127.0.0.1"


def test_host_allowed_matches_subdomains_only_on_dot_boundary():
    assert host_allowed("shop.example.com", ["example.com"])
    assert host_allowed("example.com", ["example.com"])
    assert not host_allowed("evilexample.com", ["example.com"])
    assert not host_allowed("example.com.evil.net", ["example.com"])


# ---------------------------------------------------------------- redaction

def test_redact_text_removes_tokens_and_keys():
    text = "Authorization: Bearer abcdefghijklmnop123 and key sk-abcdefghijklmnopqrstu"
    cleaned = redact_text(text)
    assert "abcdefghijklmnop123" not in cleaned
    assert "sk-abcdefghijklmnopqrstu" not in cleaned
    assert "[REDACTED]" in cleaned


def test_redact_url_strips_sensitive_query_and_credentials():
    cleaned = redact_url("https://user:pw@example.com/a?token=secret123&page=2")
    assert "secret123" not in cleaned
    assert "pw@" not in cleaned
    assert "page=2" in cleaned


def test_redact_value_masks_sensitive_keys_recursively():
    data = redact_value({"password": "hunter2", "nested": {"api_key": "x"}, "name": "ok"})
    assert data == {"password": "[REDACTED]", "nested": {"api_key": "[REDACTED]"}, "name": "ok"}


# ---------------------------------------------------------------- actions

def test_unknown_action_is_rejected():
    with pytest.raises(ValueError, match="Unknown action"):
        validate_step("drop_database", None, None)


def test_selector_and_value_requirements():
    with pytest.raises(ValueError, match="requires a selector"):
        validate_step("click", None, None)
    with pytest.raises(ValueError, match="requires a value"):
        validate_step("fill", "#x", None)


def test_repeated_click_requires_count_and_bounds():
    with pytest.raises(ValueError):
        validate_step("repeated_click", "#b", {"interval_ms": 100})
    with pytest.raises(ValueError):
        validate_step("repeated_click", "#b", {"count": 5000})
    validate_step("repeated_click", "#b", {"count": 10})


def test_alignment_needs_two_selectors():
    with pytest.raises(ValueError, match="at least two"):
        validate_step("assert_alignment", None, {"selectors": ["#a"]})


def test_approval_rules():
    assert requires_approval("delete", None)
    assert requires_approval("repeated_click", {"count": 50})
    assert not requires_approval("repeated_click", {"count": 10})
    assert not requires_approval("click", None)


# ---------------------------------------------------------------- plan validation

def _plan(steps, title="Case"):
    return {"test_cases": [{"title": title, "priority": "high", "steps": steps}]}


def test_valid_plan_passes_and_normalises():
    plan = _plan([
        {"action_type": "navigate", "value": "/#register"},
        {"action_type": "assert_visible", "selector": "#regName", "expected_result": "visible"},
    ])
    cases = validate_plan(plan, "http://127.0.0.1:8001")
    assert cases[0]["priority"] == "high"
    assert cases[0]["steps"][1]["action_type"] == "assert_visible"


def test_plan_needs_an_assertion():
    with pytest.raises(PlanInvalid, match="no assertion"):
        validate_plan(_plan([{"action_type": "click", "selector": "#a"}]), "http://x.test")


def test_plan_cannot_navigate_outside_target_host():
    plan = _plan([{"action_type": "navigate", "value": "https://evil.example.net/"},
                  {"action_type": "assert_title", "value": "x"}])
    with pytest.raises(PlanInvalid, match="outside the session target"):
        validate_plan(plan, "http://127.0.0.1:8001")


def test_plan_rejects_unknown_actions_and_empty_plans():
    with pytest.raises(PlanInvalid):
        validate_plan(_plan([{"action_type": "run_shell", "value": "rm -rf /"}]), "http://x.test")
    with pytest.raises(PlanInvalid, match="no test_cases"):
        validate_plan({"test_cases": []}, "http://x.test")


def test_plan_priority_defaults_to_medium_when_unknown():
    plan = {"test_cases": [{"title": "T", "priority": "urgent",
                            "steps": [{"action_type": "assert_title", "value": "x"}]}]}
    assert validate_plan(plan, "http://x.test")[0]["priority"] == "medium"


def test_chat_secrets_become_placeholders_and_are_filled_back():
    from app.security.redaction import extract_secrets, fill_placeholders, mask_secrets

    text = "login with email : ajay@gmail.com password -- demopass, then otp: 123456"
    masked, mapping = extract_secrets(text)
    assert "demopass" not in masked and "123456" not in masked
    assert mapping == {"{{SECRET_1}}": "demopass", "{{SECRET_2}}": "123456"}
    assert fill_placeholders({"value": ["{{SECRET_1}}"]}, mapping) == {"value": ["demopass"]}
    shown = mask_secrets(text)
    assert "demopass" not in shown and "[REDACTED]" in shown
    assert "ajay@gmail.com" in shown  # test data the user typed on purpose stays readable
    assert mask_secrets("check the password field is required") == "check the password field is required"
    # The general redaction pass that runs before the model call must keep the placeholders intact.
    from app.security.redaction import redact_text
    masked, mapping = extract_secrets("valid login: demo@example.com password: demopass123 must succeed")
    assert redact_text(masked) == masked
    assert "{{SECRET_1}}" in masked and mapping["{{SECRET_1}}"] == "demopass123"


def test_resolve_model_name_adds_a_missing_namespace_only_when_unambiguous():
    from app.services.providers import resolve_model_name

    catalogue = ["nvidia/nemotron-3.5-super-vl-120b-a12b", "meta/llama-3.1-8b", "other/llama-3.1-8b"]
    assert resolve_model_name("nemotron-3.5-super-vl-120b-a12b", catalogue) == catalogue[0]
    assert resolve_model_name(catalogue[0], catalogue) is None  # already right
    assert resolve_model_name("llama-3.1-8b", catalogue) is None  # ambiguous

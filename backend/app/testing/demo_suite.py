"""Test cases for the bundled demo website (demo-website/index.html).

Each case records its ground truth in EXPECTED_STATUS. The demo has planted
defects, so the defect cases are expected to FAIL and the controls to PASS.
The test suite verifies that the platform reaches these verdicts through real
browser execution. Serve the demo with: python -m http.server 8001 --directory demo-website
"""

from __future__ import annotations

from typing import Any, Dict, List

DEMO_SUITE_NAME = "Demo website (controlled defects)"

REG_FIELDS = [
    ("#regName", "Test User"),
    ("#regEmail", "tester@example.com"),
    ("#regPassword", "Passw0rd!"),
    ("#regConfirmPassword", "Passw0rd!"),
]


def _fill_registration(valid_email: bool = True) -> List[Dict[str, Any]]:
    steps = []
    for selector, value in REG_FIELDS:
        if selector == "#regEmail" and not valid_email:
            value = "not-an-email"
        steps.append({"action_type": "fill", "selector": selector, "value": value,
                      "expected_result": f"{selector} accepts input"})
    return steps


def _step(action, selector=None, value=None, expected=None):
    return {"action_type": action, "selector": selector, "value": value, "expected_result": expected}


DEMO_CASES: List[Dict[str, Any]] = [
    {
        "key": "login_valid",
        "title": "Login with valid demo credentials",
        "description": "Control case: a correct login shows the success message.",
        "category": "functional",
        "priority": "high",
        "expected_result": "Success message is shown after a valid login.",
        "steps": [
            _step("navigate", value="/"),
            _step("fill", "#loginEmail", "demo@example.com", "Email field accepts input"),
            _step("fill", "#loginPassword", "demopass123", "Password field accepts input"),
            _step("click", "#loginForm button[type=submit]", expected="Login submitted"),
            _step("assert_text", "#loginResult", "Login successful!", "Success message appears"),
        ],
    },
    {
        "key": "reg_alignment",
        "title": "Registration input fields share the same left edge",
        "description": "Visual alignment check (tolerance 3 CSS px).",
        "category": "ui",
        "priority": "medium",
        "expected_result": "Registration inputs share the same left edge within 3px.",
        "steps": [
            _step("navigate", value="/#register"),
            _step("assert_alignment", None,
                  {"selectors": ["#regName", "#regEmail", "#regPassword", "#regConfirmPassword"],
                   "axis": "left", "tolerance_px": 3},
                  "Left edges within 3px"),
        ],
    },
    {
        "key": "reg_required",
        "title": "Registration rejects submission with empty required fields",
        "description": "Clicking Register with no data must not show a success message.",
        "category": "validation",
        "priority": "high",
        "expected_result": "No success message when required fields are empty.",
        "steps": [
            _step("navigate", value="/#register"),
            _step("click", "#regBtn", expected="Register clicked with empty form"),
            _step("assert_hidden", "#regResult", None, "Success message is not shown"),
        ],
    },
    {
        "key": "reg_invalid_email",
        "title": "Registration rejects an invalid email address",
        "description": (
            "The browser flags 'not-an-email' as invalid (control check), but the application "
            "must also refuse to submit it. The demo accepts it, which is the planted defect."
        ),
        "category": "validation",
        "priority": "high",
        "expected_result": "No success message is shown for an invalid email.",
        "steps": [
            _step("navigate", value="/#register"),
            *_fill_registration(valid_email=False),
            _step("assert_valid", "#regEmail", False, "Email input reports invalid (checkValidity)"),
            _step("click", "#regBtn", expected="Register clicked with invalid email"),
            _step("assert_hidden", "#regResult", None, "No success message for an invalid email"),
        ],
    },
    {
        "key": "reg_duplicate",
        "title": "Registration click 10 times creates one submission",
        "description": "Repeated click of Register; only one submission expected for one logical submission.",
        "category": "functional",
        "priority": "high",
        "expected_result": "At most one success message for one logical registration.",
        "steps": [
            _step("navigate", value="/#register"),
            *_fill_registration(valid_email=True),
            _step("repeated_click", "#regBtn",
                  {"count": 10, "interval_ms": 150, "success_selector": "#regResult",
                   "expect_max_success": 1},
                  "At most one success message"),
        ],
    },
    {
        "key": "broken_nav",
        "title": "Navigation link 'Broken Link' leads to a page section",
        "description": "The header link points to #broken, which does not exist.",
        "category": "navigation",
        "priority": "medium",
        "expected_result": "Clicking the link shows the target section.",
        "steps": [
            _step("navigate", value="/"),
            _step("click", "a.broken", expected="Broken link clicked"),
            _step("assert_visible", "#broken", None, "Target section is visible"),
        ],
    },
    {
        "key": "console_error",
        "title": "Page loads without JavaScript console errors",
        "description": "The demo logs console errors on load (planted defect).",
        "category": "functional",
        "priority": "medium",
        "expected_result": "No console errors are logged on page load.",
        "steps": [
            _step("navigate", value="/"),
            _step("wait_ms", value=1500),
            _step("assert_no_console_errors", None, None, "No console errors"),
        ],
    },
    {
        "key": "api_error",
        "title": "API request from 'Trigger API Error' succeeds",
        "description": "The demo calls /api/nonexistent-endpoint; the response should be 200.",
        "category": "network",
        "priority": "high",
        "expected_result": "The API call returns HTTP 200.",
        "steps": [
            _step("navigate", value="/#console-test"),
            _step("click", "#apiErrorBtn", expected="API error button clicked"),
            _step("wait_ms", value=800),
            _step("assert_network", None,
                  {"url_contains": "/api/nonexistent-endpoint", "status": 200, "min_count": 1},
                  "HTTP 200 from the API endpoint"),
        ],
    },
    {
        "key": "mobile_overflow",
        "title": "No horizontal overflow on a 375px mobile viewport",
        "description": "Responsive check on a phone-sized viewport.",
        "category": "responsive",
        "priority": "medium",
        "expected_result": "Page width fits the viewport.",
        "steps": [
            _step("navigate", value="/"),
            _step("resize", None, {"width": 375, "height": 812}, "Mobile viewport"),
            _step("assert_no_horizontal_overflow", None, None, "No horizontal scroll"),
        ],
    },
    {
        "key": "accessibility_label",
        "title": "Search input has an accessible label",
        "description": "The search field only has a placeholder (WCAG 1.3.1 / 3.3.2).",
        "category": "accessibility",
        "priority": "medium",
        "expected_result": "The search input has an associated label.",
        "steps": [
            _step("navigate", value="/#search"),
            _step("assert_labelled", "#searchInput", None, "Search input is labelled"),
        ],
    },
    {
        "key": "search_control",
        "title": "Search shows results for the query",
        "description": "Control case: search echoes the query.",
        "category": "functional",
        "priority": "low",
        "expected_result": "Results mention the query.",
        "steps": [
            _step("navigate", value="/#search"),
            _step("fill", "#searchInput", "laptop", "Query entered"),
            _step("click", "#searchForm button[type=submit]", expected="Search submitted"),
            _step("assert_text", "#searchResults", "Search results for: laptop", "Results mention the query"),
        ],
    },
    {
        "key": "table_control",
        "title": "Add row increases the data table row count",
        "description": "Control case: Add Row appends one row.",
        "category": "functional",
        "priority": "low",
        "expected_result": "Row count increases from 3 to 4.",
        "steps": [
            _step("navigate", value="/#table"),
            _step("assert_count", "#tableBody tr", {"equals": 3}, "Three starting rows"),
            _step("click", "#addRowBtn", expected="Add Row clicked"),
            _step("assert_count", "#tableBody tr", {"equals": 4}, "Four rows after adding one"),
        ],
    },
]

# Ground truth used by the test suite. Defect cases must FAIL; controls must PASS.
EXPECTED_STATUS: Dict[str, str] = {
    "login_valid": "PASS",
    "reg_alignment": "FAIL",
    "reg_required": "FAIL",
    "reg_invalid_email": "FAIL",
    "reg_duplicate": "FAIL",
    "broken_nav": "FAIL",
    "console_error": "FAIL",
    "api_error": "FAIL",
    "mobile_overflow": "FAIL",
    "accessibility_label": "FAIL",
    "search_control": "PASS",
    "table_control": "PASS",
}

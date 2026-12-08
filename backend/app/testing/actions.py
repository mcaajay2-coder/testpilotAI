"""Browser action vocabulary, validation and deterministic execution.

Every step a test case contains is one of the actions below. The same
vocabulary is used by the AI planner (its output is validated against it), by
the deterministic runner (no LLM needed for regression runs) and by the
Playwright code exporter.

Result statuses (never "passed" just because an action ran):
- PASS          an assertion held, with the measured value recorded
- FAIL          an assertion did not hold, with the measured value recorded
- BLOCKED       the application blocked the action (e.g. a disabled button)
- SKIPPED       the step was not run (e.g. an earlier step aborted the case)
- INCONCLUSIVE  the step could not be verified (timeout, missing element, error)
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from app.core.config import settings
from app.security.redaction import redact_text

PASS = "PASS"
FAIL = "FAIL"
BLOCKED = "BLOCKED"
SKIPPED = "SKIPPED"
INCONCLUSIVE = "INCONCLUSIVE"
RESULT_STATUSES = (PASS, FAIL, BLOCKED, SKIPPED, INCONCLUSIVE)

# action -> (needs_selector, needs_value)
ACTIONS: Dict[str, tuple] = {
    "navigate": (False, True),
    "reload": (False, False),
    "go_back": (False, False),
    "click": (True, False),
    "double_click": (True, False),
    "repeated_click": (True, True),
    "fill": (True, True),
    "clear": (True, False),
    "press": (False, True),
    "select": (True, True),
    "check": (True, False),
    "uncheck": (True, False),
    "hover": (True, False),
    "scroll": (False, False),
    "resize": (False, True),
    "wait_for": (True, False),
    "wait_ms": (False, True),
    "wait_for_idle": (False, False),
    "visit_module": (False, True),
    "screenshot": (False, False),
    "assert_visible": (True, False),
    "assert_hidden": (True, False),
    "assert_text": (False, True),
    "assert_url": (False, True),
    "assert_title": (False, True),
    "assert_count": (True, True),
    "assert_enabled": (True, False),
    "assert_disabled": (True, False),
    "assert_input_value": (True, True),
    "assert_valid": (True, True),
    "assert_labelled": (True, False),
    "assert_css": (True, True),
    "assert_alignment": (False, True),
    "assert_no_horizontal_overflow": (False, False),
    "assert_no_console_errors": (False, False),
    "assert_network": (False, True),
    "assert_no_server_errors": (False, False),
}

ASSERTION_PREFIX = "assert_"
# Actions that change or destroy data; these always need approval.
DESTRUCTIVE_ACTIONS = {"delete", "remove_record", "payment", "send_email", "change_password"}

DEFAULT_ALIGNMENT_TOLERANCE_PX = 3


def is_assertion(action_type: str) -> bool:
    return action_type.startswith(ASSERTION_PREFIX)


def validate_step(action_type: str, selector: Optional[str], value: Any) -> None:
    """Raise ValueError if a step is malformed. Called before anything is saved or run."""
    if action_type not in ACTIONS:
        raise ValueError(f"Unknown action '{action_type}'. Allowed: {', '.join(sorted(ACTIONS))}")
    needs_selector, needs_value = ACTIONS[action_type]
    if needs_selector and not (selector and selector.strip()):
        raise ValueError(f"Action '{action_type}' requires a selector")
    if needs_value and value is None:
        raise ValueError(f"Action '{action_type}' requires a value")
    if action_type == "repeated_click":
        if not isinstance(value, dict) or not isinstance(value.get("count"), int):
            raise ValueError("repeated_click value must be an object with an integer 'count'")
        if not 1 <= value["count"] <= 1000:
            raise ValueError("repeated_click count must be between 1 and 1000")
    if action_type == "visit_module":
        if not isinstance(value, dict) or not (selector or value.get("url")):
            raise ValueError("visit_module needs a selector or a value with 'url' (and optionally 'label', 'home')")
    if action_type == "assert_alignment":
        if not isinstance(value, dict) or len(value.get("selectors", [])) < 2:
            raise ValueError("assert_alignment value needs 'selectors' with at least two entries")


def requires_approval(action_type: str, value: Any) -> bool:
    if action_type in DESTRUCTIVE_ACTIONS:
        return True
    if action_type == "repeated_click" and isinstance(value, dict):
        return int(value.get("count", 0)) > settings.repeated_click_approval_threshold
    return False


@dataclass
class StepOutcome:
    status: str
    actual: str
    expected: Optional[str] = None
    duration_ms: int = 0
    measured: Dict[str, Any] = field(default_factory=dict)
    evidence: List[str] = field(default_factory=list)
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "actual": self.actual,
            "expected": self.expected,
            "duration_ms": self.duration_ms,
            "measured": self.measured,
            "evidence": self.evidence,
            "error": self.error,
        }


class ActionError(Exception):
    """An action could not be performed or verified (maps to INCONCLUSIVE)."""


class ExecutionContext:
    """Per-session state shared by steps: the page, logs and artifact directory.

    With a browser handle, `page` is the session's active page, so steps follow a
    page the site opened in a new tab.
    """

    def __init__(self, page, artifact_dir, base_url: str, network_logs: list, console_logs: list, page_errors: list,
                 handle=None, notify: Optional[Callable[[str, Dict[str, Any]], None]] = None,
                 should_stop: Optional[Callable[[], bool]] = None):
        self._page = page
        self.handle = handle
        self.artifact_dir = artifact_dir
        self.base_url = base_url
        self.network_logs = network_logs
        self.console_logs = console_logs
        self.page_errors = page_errors
        self._shot_counter = 0
        self.notify = notify or (lambda event, payload: None)
        self.should_stop = should_stop or (lambda: False)
        # Where the current test case started in the logs, and problems found during it.
        self.case_network_mark = 0
        self.case_console_mark = 0
        self.case_error_mark = 0
        self.findings: List[Dict[str, Any]] = []

    @property
    def page(self):
        return self.handle.page if self.handle is not None else self._page

    def begin_case(self) -> None:
        self.case_network_mark = len(self.network_logs)
        self.case_console_mark = len(self.console_logs)
        self.case_error_mark = len(self.page_errors)
        self.findings = []

    async def settle(self, max_ms: int = 5000) -> None:
        """Wait for the page's network to go quiet (instead of a fixed sleep)."""
        if self.handle is not None:
            await self.handle.wait_for_idle(max_ms=max_ms)
        else:
            try:
                await self.page.wait_for_load_state("networkidle", timeout=max_ms)
            except Exception:
                pass

    async def screenshot(self, label: str) -> str:
        self._shot_counter += 1
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in label)[:60]
        name = f"{self._shot_counter:03d}_{safe}.png"
        path = self.artifact_dir / name
        await self.page.screenshot(path=str(path))
        return name


def _measure_ms(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


def _resolve_url(base_url: str, target: str) -> str:
    if target.startswith(("http://", "https://")):
        return target
    return base_url.rstrip("/") + "/" + target.lstrip("/")


async def _locator_info(ctx: ExecutionContext, selector: str):
    loc = ctx.page.locator(selector)
    return loc, await loc.count()


async def _first_visible_or_fail(ctx: ExecutionContext, selector: str, timeout: int):
    """The first *visible* element matching the selector (a text selector often also
    matches hidden copies, e.g. in a collapsed menu), else the first match."""
    matches = ctx.page.locator(selector)
    try:
        await matches.first.wait_for(state="attached", timeout=timeout)
    except Exception as exc:  # Playwright TimeoutError
        raise ActionError(f"Element not found on the page: {selector}") from exc
    count = await matches.count()
    if count > 1:
        for i in range(min(count, 20)):
            if await matches.nth(i).is_visible():
                return matches.nth(i)
    return matches.first


async def execute_step(ctx: ExecutionContext, step: Dict[str, Any]) -> StepOutcome:
    """Run one step and return its outcome. Never raises for ordinary failures."""
    action = step["action_type"]
    selector = step.get("selector")
    value = step.get("value")
    expected = step.get("expected_result")
    timeout = settings.action_timeout
    start = time.monotonic()
    outcome = StepOutcome(status=INCONCLUSIVE, actual="", expected=expected)
    try:
        if action == "navigate":
            url = _resolve_url(ctx.base_url, str(value))
            response = await ctx.page.goto(url, wait_until="domcontentloaded", timeout=settings.browser_timeout)
            await ctx.settle(6000)
            outcome.actual = f"Navigated to {ctx.page.url} (HTTP {response.status if response else 'n/a'})"
            outcome.status = PASS
            outcome.measured = {"url": ctx.page.url, "http_status": response.status if response else None}

        elif action == "reload":
            await ctx.page.reload(wait_until="domcontentloaded", timeout=settings.browser_timeout)
            await ctx.settle(6000)
            outcome.actual, outcome.status = f"Reloaded {ctx.page.url}", PASS

        elif action == "go_back":
            await ctx.page.go_back(wait_until="domcontentloaded", timeout=settings.browser_timeout)
            await ctx.settle(6000)
            outcome.actual, outcome.status = f"Went back to {ctx.page.url}", PASS

        elif action == "click":
            loc = await _first_visible_or_fail(ctx, selector, timeout)
            await loc.click(timeout=timeout)
            await ctx.settle(5000)
            outcome.actual, outcome.status = f"Clicked {selector}", PASS

        elif action == "double_click":
            loc = await _first_visible_or_fail(ctx, selector, timeout)
            await loc.dblclick(timeout=timeout)
            await ctx.settle(5000)
            outcome.actual, outcome.status = f"Double-clicked {selector}", PASS

        elif action == "repeated_click":
            outcome = await _repeated_click(ctx, selector, value, expected)

        elif action == "fill":
            loc = await _first_visible_or_fail(ctx, selector, timeout)
            input_type = (await loc.get_attribute("type")) or "text"
            await loc.fill(str(value), timeout=timeout)
            shown = "[REDACTED]" if input_type == "password" else str(value)
            outcome.actual, outcome.status = f"Filled {selector} with {shown!r}", PASS
            outcome.measured = {"input_type": input_type}

        elif action == "clear":
            loc = await _first_visible_or_fail(ctx, selector, timeout)
            await loc.fill("", timeout=timeout)
            outcome.actual, outcome.status = f"Cleared {selector}", PASS

        elif action == "press":
            await ctx.page.keyboard.press(str(value))
            if str(value) in ("Enter", "NumpadEnter"):
                await ctx.settle(5000)
            outcome.actual, outcome.status = f"Pressed {value}", PASS

        elif action == "select":
            loc = await _first_visible_or_fail(ctx, selector, timeout)
            await loc.select_option(str(value), timeout=timeout)
            outcome.actual, outcome.status = f"Selected {value!r} in {selector}", PASS

        elif action in ("check", "uncheck"):
            loc = await _first_visible_or_fail(ctx, selector, timeout)
            if action == "check":
                await loc.check(timeout=timeout)
            else:
                await loc.uncheck(timeout=timeout)
            outcome.actual, outcome.status = f"{action.capitalize()}ed {selector}", PASS

        elif action == "hover":
            loc = await _first_visible_or_fail(ctx, selector, timeout)
            await loc.hover(timeout=timeout)
            outcome.actual, outcome.status = f"Hovered {selector}", PASS

        elif action == "scroll":
            if selector:
                loc = await _first_visible_or_fail(ctx, selector, timeout)
                await loc.scroll_into_view_if_needed(timeout=timeout)
            else:
                amount = (value or {}).get("y", 800) if isinstance(value, dict) else 800
                await ctx.page.mouse.wheel(0, amount)
            outcome.actual, outcome.status = "Scrolled", PASS

        elif action == "resize":
            width, height = int(value["width"]), int(value["height"])
            await ctx.page.set_viewport_size({"width": width, "height": height})
            outcome.actual, outcome.status = f"Viewport set to {width}x{height}", PASS
            outcome.measured = {"width": width, "height": height}

        elif action == "wait_for":
            state = (value or {}).get("state", "visible") if isinstance(value, dict) else "visible"
            wait_ms = (value or {}).get("timeout_ms", timeout) if isinstance(value, dict) else timeout
            await ctx.page.locator(selector).first.wait_for(state=state, timeout=wait_ms)
            outcome.actual, outcome.status = f"{selector} is {state}", PASS

        elif action == "wait_for_idle":
            max_ms = int((value or {}).get("max_ms", 8000)) if isinstance(value, dict) else 8000
            start_wait = time.monotonic()
            await ctx.settle(max_ms)
            outcome.actual, outcome.status = f"Page settled after {_measure_ms(start_wait)} ms", PASS

        elif action == "visit_module":
            from app.browser.explorer import visit_module
            outcome = await visit_module(ctx, selector, value)
            outcome.expected = expected

        elif action == "wait_ms":
            await ctx.page.wait_for_timeout(int(value))
            outcome.actual, outcome.status = f"Waited {value} ms", PASS

        elif action == "screenshot":
            name = await ctx.screenshot(str(value or "manual"))
            outcome.actual, outcome.status = "Screenshot captured", PASS
            outcome.evidence.append(name)

        else:
            outcome = await _run_assertion(ctx, action, selector, value, expected)

    except ActionError as exc:
        outcome.status = INCONCLUSIVE
        outcome.actual = str(exc)
        outcome.error = str(exc)
    except Exception as exc:  # Playwright errors: timeouts, detached nodes, navigation errors
        message = f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else exc}"
        if is_assertion(action) and outcome.status == INCONCLUSIVE and not outcome.actual:
            outcome.status = FAIL
            outcome.actual = f"Assertion could not be satisfied: {message}"
        else:
            outcome.status = INCONCLUSIVE
            outcome.actual = f"Action failed: {message}"
        outcome.error = message

    outcome.duration_ms = _measure_ms(start)
    return outcome


async def _run_assertion(ctx: ExecutionContext, action: str, selector, value, expected) -> StepOutcome:
    page = ctx.page
    out = StepOutcome(status=INCONCLUSIVE, actual="", expected=expected)

    if action in ("assert_visible", "assert_hidden"):
        count = await page.locator(selector).count()
        visible = count > 0 and await page.locator(selector).first.is_visible()
        want_visible = action == "assert_visible"
        out.measured = {"count": count, "visible": visible}
        out.status = PASS if visible == want_visible else FAIL
        expected_word = "visible" if want_visible else "hidden"
        found_word = "visible" if visible else "not visible"
        out.actual = f"{selector}: expected {expected_word}, found {found_word} (matches: {count})"

    elif action == "assert_text":
        if isinstance(value, dict):
            needles = [str(v) for v in value.get("any_of", [])] if value.get("any_of") else [str(value.get("text", ""))]
            exact = bool(value.get("exact", False))
            scope = value.get("selector") or selector
        else:
            needles, exact, scope = [str(value)], False, selector
        if scope:
            text = await page.locator(scope).first.inner_text(timeout=settings.action_timeout)
        else:
            text = await page.inner_text("body", timeout=settings.action_timeout)
        normalized = " ".join(text.split())
        # any_of lists likely phrasings, so it ignores case; a single needle stays case-sensitive.
        ignore_case = isinstance(value, dict) and bool(value.get("any_of") or value.get("ignore_case"))

        def contains(needle: str) -> bool:
            if exact:
                return normalized == needle
            return needle.lower() in normalized.lower() if ignore_case else needle in normalized

        found = [n for n in needles if contains(n)]
        matched = bool(found)
        out.measured = {"text": normalized[:300], "matched": found}
        out.status = PASS if matched else FAIL
        wanted = needles[0] if len(needles) == 1 else f"any of {needles}"
        verb = "equals" if exact else "contains"
        if matched:
            where = f"in {scope}" if scope else "somewhere on the page (not scoped to an element)"
            out.actual = f"Text {verb} {found[0]!r} {where}"
        else:
            excerpt = redact_text(normalized[:160]) or ""
            out.actual = f"Expected text that {verb} {wanted!r}; not found. Page text starts: {excerpt!r}"

    elif action == "assert_url":
        url = page.url
        if isinstance(value, dict):
            ok = True
            if "equals" in value:
                ok = ok and url == _resolve_url(ctx.base_url, value["equals"])
            if "contains" in value:
                ok = ok and value["contains"] in url
            if "not_contains" in value:
                ok = ok and value["not_contains"] not in url
        else:
            ok = str(value) in url
        out.measured = {"url": url}
        out.status = PASS if ok else FAIL
        out.actual = f"URL is {url}"

    elif action == "assert_title":
        title = await page.title()
        out.measured = {"title": title}
        out.status = PASS if str(value) in title else FAIL
        out.actual = f"Title is {title!r}"

    elif action == "assert_count":
        count = await page.locator(selector).count()
        out.measured = {"count": count}
        if isinstance(value, dict):
            ok = True
            if "min" in value:
                ok = ok and count >= int(value["min"])
            if "max" in value:
                ok = ok and count <= int(value["max"])
            if "equals" in value:
                ok = ok and count == int(value["equals"])
        else:
            ok = count == int(value)
        out.status = PASS if ok else FAIL
        out.actual = f"{selector} matched {count} element(s)"

    elif action in ("assert_enabled", "assert_disabled"):
        loc = await _first_visible_or_fail(ctx, selector, settings.action_timeout)
        disabled = await loc.is_disabled()
        out.measured = {"disabled": disabled}
        want_enabled = action == "assert_enabled"
        out.status = PASS if (not disabled) == want_enabled else FAIL
        out.actual = f"{selector} is {'disabled' if disabled else 'enabled'}"

    elif action == "assert_input_value":
        loc = await _first_visible_or_fail(ctx, selector, settings.action_timeout)
        current = await loc.input_value()
        out.measured = {"value_length": len(current)}
        out.status = PASS if current == str(value) else FAIL
        out.actual = f"Input value length {len(current)} (expected {len(str(value))})"

    elif action == "assert_valid":
        loc = await _first_visible_or_fail(ctx, selector, settings.action_timeout)
        valid = await loc.evaluate("el => el.checkValidity()")
        want_valid = bool(value)
        out.measured = {"valid": valid}
        out.status = PASS if valid == want_valid else FAIL
        out.actual = f"{selector} checkValidity() = {valid}"

    elif action == "assert_labelled":
        loc = await _first_visible_or_fail(ctx, selector, settings.action_timeout)
        info = await loc.evaluate(
            """el => {
                const id = el.id;
                const byFor = id ? document.querySelector(`label[for="${id}"]`) : null;
                const wrapped = el.closest('label');
                const aria = el.getAttribute('aria-label');
                const labelledby = el.getAttribute('aria-labelledby');
                return {
                  label: !!(byFor || wrapped || (aria && aria.trim()) || (labelledby && document.getElementById(labelledby))),
                  placeholder: el.getAttribute('placeholder') || ''
                };
            }"""
        )
        out.measured = info
        out.status = PASS if info["label"] else FAIL
        out.actual = (
            f"{selector} has an associated label"
            if info["label"]
            else f"{selector} has no associated <label>, aria-label or aria-labelledby"
            + (f" (placeholder only: {info['placeholder']!r})" if info["placeholder"] else "")
        )

    elif action == "assert_css":
        loc = await _first_visible_or_fail(ctx, selector, settings.action_timeout)
        prop = str(value["property"])
        actual_value = await loc.evaluate(f"el => getComputedStyle(el).getPropertyValue({json.dumps(prop)})")
        out.measured = {prop: actual_value}
        if "equals" in value:
            ok = actual_value.strip() == str(value["equals"]).strip()
        else:
            ok = True
        out.status = PASS if ok else FAIL
        out.actual = f"{prop} = {actual_value.strip()}"

    elif action == "assert_alignment":
        tolerance = float((value or {}).get("tolerance_px", DEFAULT_ALIGNMENT_TOLERANCE_PX))
        axis = (value or {}).get("axis", "left")
        if axis not in ("left", "top"):
            raise ActionError("assert_alignment axis must be 'left' or 'top'")
        boxes = {}
        for sel in value["selectors"]:
            loc = await _first_visible_or_fail(ctx, sel, settings.action_timeout)
            box = await loc.bounding_box()
            if box is None:
                raise ActionError(f"No bounding box for {sel}")
            boxes[sel] = {"x": box["x"], "y": box["y"], "width": box["width"], "height": box["height"]}
        key = "x" if axis == "left" else "y"
        positions = {s: round(b[key], 2) for s, b in boxes.items()}
        spread = max(positions.values()) - min(positions.values())
        out.measured = {"axis": axis, "positions": positions, "spread_px": round(spread, 2), "tolerance_px": tolerance}
        out.status = PASS if spread <= tolerance else FAIL
        out.actual = (
            f"{axis.capitalize()} edges differ by {spread:.1f}px across {len(positions)} elements "
            f"(tolerance {tolerance:g}px)"
        )

    elif action == "assert_no_horizontal_overflow":
        tolerance = int((value or {}).get("tolerance_px", 1)) if isinstance(value, dict) else 1
        metrics = await page.evaluate(
            """() => ({
                viewport: document.documentElement.clientWidth,
                scrollWidth: document.documentElement.scrollWidth,
                bodyScrollWidth: document.body.scrollWidth
            })"""
        )
        overflow = max(metrics["scrollWidth"], metrics["bodyScrollWidth"]) - metrics["viewport"]
        out.measured = {**metrics, "overflow_px": overflow}
        out.status = PASS if overflow <= tolerance else FAIL
        out.actual = f"Page is {overflow}px wider than the {metrics['viewport']}px viewport"

    elif action == "assert_no_console_errors":
        allow = []
        if isinstance(value, dict):
            allow = [str(p) for p in value.get("allow", [])]
        errors = [
            m for m in ctx.console_logs
            if m["type"] == "error" and not any(p in m["text"] for p in allow)
        ]
        errors += [{"type": "pageerror", "text": e} for e in ctx.page_errors]
        out.measured = {"error_count": len(errors), "errors": [e["text"][:200] for e in errors[:10]]}
        out.status = PASS if not errors else FAIL
        out.actual = f"{len(errors)} console/page error(s) recorded"

    elif action == "assert_network":
        spec = value if isinstance(value, dict) else {"url_contains": str(value)}
        matches = [
            r for r in ctx.network_logs
            if r["type"] == "response" and spec.get("url_contains", "") in r["url"]
            and (spec.get("method") is None or r.get("method") == spec["method"])
        ]
        statuses = [r["status"] for r in matches]
        ok = bool(matches)
        if "status" in spec:
            ok = ok and all(s == int(spec["status"]) for s in statuses)
        if "min_count" in spec:
            ok = ok and len(matches) >= int(spec["min_count"])
        if "max_count" in spec:
            ok = ok and len(matches) <= int(spec["max_count"])
        out.measured = {"matched": len(matches), "statuses": statuses[:20]}
        out.status = PASS if ok else FAIL
        out.actual = f"{len(matches)} matching response(s), statuses {statuses[:10]}"

    elif action == "assert_no_server_errors":
        out = await _assert_no_server_errors(ctx, value, expected)

    else:
        raise ActionError(f"Action '{action}' is not implemented")

    return out


async def _assert_no_server_errors(ctx: ExecutionContext, value, expected) -> StepOutcome:
    """Fail if, since this test case started, any request returned HTTP 5xx, a request to
    the site failed outright, or the page showed a server error message.

    Problems found by visit_module say which click caused them."""
    from app.browser.explorer import ERROR_TEXT, _same_site

    spec = value if isinstance(value, dict) else {}
    include_4xx = bool(spec.get("include_4xx", False))
    entries = ctx.network_logs[ctx.case_network_mark:]
    bad = [r for r in entries if r["type"] == "response"
           and (r.get("status", 0) >= 500 or (include_4xx and 400 <= r.get("status", 0) < 500
                                               and r.get("resource_type") in ("xhr", "fetch", "document")))]
    failed = [r for r in entries if r["type"] == "failed" and r.get("resource_type") in ("xhr", "fetch", "document")
              and _same_site(r["url"], ctx.base_url)]
    where: Dict[tuple, str] = {}
    texts: List[str] = []
    for f in ctx.findings:
        for e in f.get("server_errors", []):
            where.setdefault((e["url"], e["status"]), f["label"])
        for t in f.get("error_text", []):
            texts.append(f"{f['label']}: “{t}”")
    if not ctx.findings:  # a planned (not explored) case: check the page as it is now
        try:
            body = await ctx.page.evaluate("() => (document.body ? document.body.innerText : '').slice(0, 200000)")
        except Exception:
            body = ""
        texts += [f"page shows “{m.group(0).strip()}”" for m in ERROR_TEXT.finditer(body)][:3]

    problems = []
    for r in bad[:10]:
        after = where.get((r["url"], r["status"]))
        problems.append(f"{r.get('method')} {r['url']} → HTTP {r['status']}" + (f" (after {after})" if after else ""))
    for r in failed[:5]:
        problems.append(f"{r.get('method')} {r['url']} failed: {r.get('error') or 'no response'}")
    problems += texts[:5]
    out = StepOutcome(status=PASS if not problems else FAIL, actual="", expected=expected)
    out.measured = {
        "server_errors": [{"method": r.get("method"), "url": r["url"], "status": r["status"]} for r in bad[:20]],
        "failed_requests": [{"method": r.get("method"), "url": r["url"], "error": r.get("error")} for r in failed[:10]],
        "error_text": texts[:10],
        "responses_checked": sum(1 for r in entries if r["type"] == "response"),
    }
    if problems:
        out.actual = f"{len(problems)} server problem(s): " + "; ".join(problems)
    else:
        out.actual = (f"No server errors: {out.measured['responses_checked']} response(s) checked, "
                      "none 5xx, no failed requests, no error page")
    return out


async def _repeated_click(ctx: ExecutionContext, selector: str, value: Dict[str, Any], expected) -> StepOutcome:
    """Click exactly `count` times and record each attempt independently.

    Evidence per attempt: whether the click was dispatched, whether the button
    was disabled (blocked by the application), the success message observed
    after the click, and matching network responses.
    """
    page = ctx.page
    count = int(value["count"])
    interval = int(value.get("interval_ms", 150))
    success_selector = value.get("success_selector")
    url_filter = value.get("url_contains")
    max_success = value.get("expect_max_success")
    max_requests = value.get("expect_max_requests")

    loc = await _first_visible_or_fail(ctx, selector, settings.action_timeout)
    attempts: List[Dict[str, Any]] = []
    shots = []
    requests_before = len(ctx.network_logs)

    for i in range(1, count + 1):
        record: Dict[str, Any] = {"attempt": i, "dispatched": False, "blocked": False, "success_observed": False}
        if await loc.is_disabled():
            record["blocked"] = True
            record["detail"] = "Button disabled by the application; click not dispatched"
            attempts.append(record)
            continue
        before_text = None
        if success_selector:
            before_text = await page.locator(success_selector).first.inner_text() if await page.locator(success_selector).count() else ""
        try:
            await loc.click(timeout=settings.action_timeout)
            record["dispatched"] = True
        except Exception as exc:
            record["detail"] = f"Click failed: {type(exc).__name__}"
            attempts.append(record)
            continue
        if success_selector and await page.locator(success_selector).count():
            after_text = await page.locator(success_selector).first.inner_text()
            record["success_observed"] = bool(after_text) and after_text != before_text
            record["message"] = " ".join(after_text.split())[:160]
        attempts.append(record)
        if interval and i < count:
            await page.wait_for_timeout(interval)

    await page.wait_for_timeout(300)
    new_requests = ctx.network_logs[requests_before:]
    relevant = [
        r for r in new_requests
        if r["type"] == "response" and (not url_filter or url_filter in r["url"])
    ]
    dispatched = sum(1 for a in attempts if a["dispatched"])
    blocked = sum(1 for a in attempts if a["blocked"])
    successes = sum(1 for a in attempts if a["success_observed"])
    measured = {
        "requested_clicks": count,
        "dispatched_clicks": dispatched,
        "blocked_attempts": blocked,
        "success_responses_observed": successes,
        "network_responses": len(relevant),
        "network_statuses": [r["status"] for r in relevant][:20],
        "attempts": attempts,
    }
    if max_success is not None:
        measured["expected_max_success"] = int(max_success)
    if max_requests is not None:
        measured["expected_max_requests"] = int(max_requests)

    failures = []
    if dispatched + blocked != count:
        failures.append("some attempts were not recorded")
    if max_success is not None and successes > int(max_success):
        failures.append(f"{successes} successful submissions for one logical submission")
    if max_requests is not None and len(relevant) > int(max_requests):
        failures.append(f"{len(relevant)} network responses (expected at most {max_requests})")

    shots.append(await ctx.screenshot(f"repeated_click_{selector}"))
    outcome = StepOutcome(
        status=FAIL if failures else PASS,
        actual=(
            f"Requested {count} clicks, dispatched {dispatched}, blocked {blocked}; "
            f"{successes} success message(s), {len(relevant)} network response(s)"
            + (f". {'; '.join(failures)}" if failures else "")
        ),
        expected=expected,
        measured=measured,
        evidence=shots,
    )
    if blocked and not dispatched:
        outcome.status = BLOCKED
        outcome.actual = f"All {count} attempts were blocked by the application (button disabled)"
    return outcome

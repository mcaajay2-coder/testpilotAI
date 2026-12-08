"""Module explorer: test every module of a site, click inside it, and find server errors.

Used when the tester asks for a sweep ("check all the modules and sub-modules for
error 500"). Instead of the AI guessing menu names, the explorer reads the real
navigation from the page open in the browser:

1. discover(): find the menu items (sidebar, top bar, drop-downs). Collapsed menus
   are expanded one at a time so their sub-modules are found too.
2. build_sweep_cases(): one test case per module: open it from the main page,
   click its tabs and safe buttons, then assert that no server error happened.
3. visit_module() (the `visit_module` step): runs that at execution time, records
   every HTTP 5xx response (including background API calls), failed requests,
   error pages ("Internal Server Error", ...) and pages opened in a new tab, and
   which click caused each one. Then it returns to the module page for the next click.

Safety: buttons whose text suggests they change or delete data (save, delete,
submit, approve, pay, send, logout, ...) are never clicked; they are listed as
skipped. Browser dialogs (confirm/alert) are dismissed, which cancels them.
Only links on the session's own site are opened.
"""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit, urlunsplit

from app.core.config import settings
from app.security.redaction import redact_text, redact_url

# Words on buttons/links that may change data, leave the app, or log out. Never clicked.
UNSAFE_WORDS = re.compile(
    r"\b(log ?out|sign ?out|logoff|delete|remove|erase|destroy|save|submit|update|edit|modify|"
    r"approve|reject|decline|confirm|cancel|pay|payment|refund|transfer|send|sms|e-?mail|mail|notify|"
    r"import|upload|export|download|print|publish|post|create|add|new|insert|register|enrol|enroll|"
    r"admit|promote|generate|reset|clear|block|unblock|deactivate|activate|disable|enable|terminate|"
    r"archive|restore|assign|allocate|lock|unlock|close|finali[sz]e|collect|book|apply|change password|"
    r"switch|impersonate|sync|run|execute|bulk)\b",
    re.IGNORECASE,
)
# Menu items that are never opened: they end the session or act on data directly.
LEAVE_WORDS = re.compile(r"\b(log ?out|sign ?out|logoff|log off|delete|remove|erase|destroy)\b", re.IGNORECASE)
# Submit buttons are clicked only when they clearly just search or filter.
SAFE_SUBMIT_WORDS = re.compile(r"\b(search|filter|find|go|show|view|apply filter)\b", re.IGNORECASE)
SKIP_HREF = re.compile(r"^(mailto:|tel:|sms:|javascript:|data:|blob:)", re.IGNORECASE)
DOWNLOAD_EXT = re.compile(r"\.(pdf|xlsx?|csv|docx?|zip|rar|7z|png|jpe?g|gif|mp4|mp3)(\?|#|$)", re.IGNORECASE)

# Text an application shows when the server failed.
ERROR_TEXT = re.compile(
    r"(internal server error|\b50[0-4]\b[^\n]{0,30}\b(error|internal|bad gateway|service unavailable|gateway)|"
    r"bad gateway|service unavailable|gateway time-?out|whitelabel error page|http status 50\d|"
    r"something went wrong|an unexpected error|unexpected error occurred|an error (has )?occurred|"
    r"application error|server error|traceback \(most recent call last\)|fatal error|"
    r"exception occurred|unhandled exception|stack ?trace|sqlstate|ora-\d{5}|nullpointerexception|"
    r"object reference not set to an instance)",
    re.IGNORECASE,
)

SWEEP_INTENT = re.compile(
    r"(\b(all|every|each|whole|entire|complete)\b[^.?!]{0,50}\b(modules?|sub ?-?modules?|menus?|menu items?|pages?|"
    r"tabs?|links?|screens?|sections?|buttons?|features?|forms?)\b"
    r"|\b(crawl|explore|sweep|smoke ?test|site ?scan)\b"
    r"|\b(error|status|code|http)\s*(code\s*)?5\d\d\b|\b5\d\d\s*(error|errors|status)\b|\b5xx\b|\bserver errors?\b)",
    re.IGNORECASE,
)

_NAV_CONTAINERS = (
    "nav, aside, header, [role=navigation], [role=menubar], [role=menu], [role=tree], "
    "[class*=sidebar i], [class*=side-bar i], [class*=sidenav i], [class*=side-nav i], [class*=sidemenu i], "
    "[class*=side-menu i], [class*=navbar i], [class*=nav-menu i], [class*=main-menu i], [class*=mainmenu i], "
    "[class*=menu-list i], [id*=sidebar i], [id*=sidenav i], [id*=menu i], [id*=navbar i]"
)

_COMMON_JS = r"""
  const NAV = %NAV%;
  const visible = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none" && s.opacity !== "0";
  };
  const esc = (v) => (window.CSS && CSS.escape ? CSS.escape(v) : v);
  const q = (v) => String(v).replace(/\\/g, "\\\\").replace(/"/g, '\\"');
  const clean = (t) => (t || "").replace(/\s+/g, " ").trim();
  const labelOf = (el) => {
    const own = clean(el.innerText || el.textContent).slice(0, 80);
    return own || clean(el.getAttribute("aria-label") || el.getAttribute("title") || el.getAttribute("value") || "").slice(0, 80);
  };
  const unique = (sel) => { try { return document.querySelectorAll(sel).length === 1; } catch (e) { return false; } };
  const selectorFor = (el) => {
    const tag = el.tagName.toLowerCase();
    if (el.id && unique("#" + esc(el.id))) return "#" + esc(el.id);
    for (const a of ["data-testid", "data-test", "data-cy"]) {
      const v = el.getAttribute(a);
      if (v && unique(`[${a}="${q(v)}"]`)) return `[${a}="${q(v)}"]`;
    }
    const href = el.getAttribute("href");
    if (href && href !== "#" && unique(`${tag}[href="${q(href)}"]`)) return `${tag}[href="${q(href)}"]`;
    for (const a of ["routerlink", "ui-sref", "aria-label", "title", "name"]) {
      const v = el.getAttribute(a);
      if (v && unique(`${tag}[${a}="${q(v)}"]`)) return `${tag}[${a}="${q(v)}"]`;
    }
    const t = labelOf(el);
    if (t) return `${tag}:has-text("${q(t.slice(0, 40))}")`;
    return null;
  };
""".replace("%NAV%", repr(_NAV_CONTAINERS))

_DISCOVER_JS = "(args) => {" + _COMMON_JS + r"""
  const ITEMS = "a, [role=menuitem], [role=treeitem], [routerlink], [ui-sref], [ng-click], [data-toggle], [data-bs-toggle], li > span, li > div, li > button";
  const out = [];
  let index = 0;
  for (const el of document.querySelectorAll(ITEMS)) {
    if (out.length >= args.maxItems) break;
    const box = el.closest(NAV);
    if (!box) continue;
    const tag = el.tagName.toLowerCase();
    if ((tag === "span" || tag === "div") && getComputedStyle(el).cursor !== "pointer") continue;
    // Skip an element nested inside another menu item (the outer one is the item).
    const outer = el.parentElement && el.parentElement.closest("a, [role=menuitem], [role=treeitem], li > button");
    if (outer && outer !== el && box.contains(outer)) continue;
    const label = labelOf(el);
    if (!label) continue;
    const rawHref = el.getAttribute("href") || el.getAttribute("routerlink") || el.getAttribute("ng-reflect-router-link") || "";
    const hrefUseless = !rawHref || rawHref === "#" || rawHref === "#!" || rawHref.toLowerCase().startsWith("javascript:");
    let url = null;
    if (!hrefUseless) {
      try { url = tag === "a" && el.href ? el.href : new URL(rawHref, location.href).href; } catch (e) { url = null; }
    }
    const li = el.closest("li");
    let sub = null;
    if (li) {
      for (const c of li.children) {
        if (c !== el && !c.contains(el) && c.querySelector && c.querySelector("a, [role=menuitem], li")) { sub = c; break; }
      }
    }
    const expandAttr = el.getAttribute("aria-expanded");
    const toggle = expandAttr !== null || el.getAttribute("aria-haspopup") === "true" || el.getAttribute("aria-haspopup") === "menu"
      || ["collapse", "dropdown"].includes(el.getAttribute("data-toggle") || el.getAttribute("data-bs-toggle") || "")
      || (!!sub && hrefUseless);
    const expanded = expandAttr === "true" || (!!sub && visible(sub));
    let parent = null;
    const parentLi = li && li.parentElement ? li.parentElement.closest("li") : null;
    if (parentLi && box.contains(parentLi)) {
      const head = parentLi.querySelector("a, [role=menuitem], button, span, div");
      parent = head ? labelOf(head) : null;
    }
    const id = String(index++);
    el.setAttribute("data-tp-nav", id);
    out.push({ id, label, url, raw_href: rawHref, selector: selectorFor(el), visible: visible(el),
               toggle, expanded, parent, tag });
  }
  return out;
}"""

_PAGE_CLICKABLES_JS = "(args) => {" + _COMMON_JS + r"""
  const out = [];
  const seen = new Set();
  const TAB = "[role=tab], .nav-tabs a, .nav-tabs button, .nav-pills a, .nav-pills button, [role=tablist] a, [role=tablist] button, .tabs a, .tab-link, .tablinks, [class*=tab-header i] a, [class*=tab-label i]";
  const BTN = "button, [role=button], input[type=button], input[type=submit], a.btn, a[class*=button i]";
  let index = 0;
  const add = (el, kind) => {
    if (seen.has(el) || out.length >= args.maxItems) return;
    seen.add(el);
    if (!visible(el) || el.disabled || el.getAttribute("aria-disabled") === "true") return;
    if (el.closest("[data-tp-nav]") || el.hasAttribute("data-tp-nav")) return;
    if (kind === "button" && el.closest(NAV) && !el.closest("[role=tablist], .nav-tabs, .nav-pills")) return;
    if (kind === "button" && el.closest("footer")) return;
    const label = labelOf(el);
    const id = String(index++);
    el.setAttribute("data-tp-click", id);
    out.push({ id, kind, label, tag: el.tagName.toLowerCase(), type: (el.getAttribute("type") || "").toLowerCase(),
               href: el.getAttribute("href"), selected: el.getAttribute("aria-selected") === "true" || el.classList.contains("active"),
               in_form: !!el.closest("form"), selector: selectorFor(el) });
  };
  document.querySelectorAll("[data-tp-click]").forEach((el) => el.removeAttribute("data-tp-click"));
  for (const el of document.querySelectorAll(TAB)) add(el, "tab");
  for (const el of document.querySelectorAll(BTN)) add(el, "button");
  return out;
}"""

_BODY_TEXT_JS = "() => (document.body ? document.body.innerText : '').slice(0, 200000)"


# ----------------------------------------------------------------- helpers


def is_sweep_request(instruction: str) -> bool:
    """True when the tester asks to check every module/page/tab, or for server errors."""
    return bool(SWEEP_INTENT.search(instruction or ""))


def _norm(url: str) -> str:
    parts = urlsplit(url or "")
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme, parts.netloc.lower(), path, parts.query, parts.fragment.rstrip("/")))


def _same_site(url: str, home: str) -> bool:
    return (urlsplit(url).hostname or "").lower() == (urlsplit(home).hostname or "").lower()


def safe_to_click(label: str, kind: str = "button", elem_type: str = "") -> bool:
    if not label:
        return kind == "tab"
    if UNSAFE_WORDS.search(label):
        return False
    if elem_type == "submit" and not SAFE_SUBMIT_WORDS.search(label):
        return False
    return True


def _error_phrases(text: str) -> set:
    return {m.group(0).strip().lower() for m in ERROR_TEXT.finditer(text or "")}


async def _visible_match(page, selector: str, timeout_ms: int = 1500):
    """The first visible element for a selector, or None."""
    if not selector:
        return None
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        try:
            loc = page.locator(selector)
            count = await loc.count()
            for i in range(min(count, 20)):
                item = loc.nth(i)
                if await item.is_visible():
                    return item
        except Exception:
            return None
        if time.monotonic() >= deadline:
            return None
        await asyncio.sleep(0.15)


# ----------------------------------------------------------------- discovery


async def discover(handle, expand: bool = True, max_toggles: int = 40) -> Dict[str, Any]:
    """Find the navigation items on the page open in `handle`.

    With expand=True, collapsed menus are opened one by one (clicking only menu
    toggles, never buttons that could change data) so sub-modules are found too.
    """
    page = handle.page
    home = page.url
    items: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []

    async def collect() -> List[Dict[str, Any]]:
        raw = await handle.page.evaluate(_DISCOVER_JS, {"maxItems": 400})
        fresh = []
        for it in raw:
            key = _norm(it["url"]) if it.get("url") else f"{it.get('parent') or ''}>{it['label']}".lower()
            if key not in items:
                items[key] = it
                order.append(key)
                fresh.append(it)
            elif it.get("visible") and not items[key].get("visible"):
                items[key].update({"selector": it["selector"], "visible": True})
        return raw

    raw = await collect()
    expanded_count = 0
    if expand:
        tried = set()
        for _ in range(max_toggles):
            candidate = next(
                (it for it in raw if it.get("toggle") and not it.get("expanded") and it.get("visible")
                 and it["label"].lower() not in tried and not LEAVE_WORDS.search(it["label"])),
                None,
            )
            if candidate is None:
                break
            tried.add(candidate["label"].lower())
            try:
                await handle.page.locator(f'[data-tp-nav="{candidate["id"]}"]').first.click(timeout=2000)
                expanded_count += 1
                await handle.wait_for_idle(max_ms=1500, quiet_ms=250)
            except Exception:
                continue
            if _norm(handle.page.url) != _norm(home):  # the toggle was a link: go back to the main page
                try:
                    await handle.page.goto(home, wait_until="domcontentloaded")
                    await handle.wait_for_idle(max_ms=3000)
                except Exception:
                    break
            raw = await collect()

    modules: List[Dict[str, Any]] = []
    skipped: List[str] = []
    for key in order:
        it = items[key]
        label = (redact_text(it["label"]) or "")[:80]
        url = it.get("url")
        if url and (SKIP_HREF.match(it.get("raw_href") or "") or DOWNLOAD_EXT.search(url) or not _same_site(url, home)):
            skipped.append(f"{label} (other site or file)")
            continue
        if LEAVE_WORDS.search(label):
            skipped.append(f"{label} (could log out or change data)")
            continue
        if not url and it.get("toggle"):
            continue  # a menu heading; its sub-items are the modules
        if not url and not it.get("selector"):
            continue
        if url and _norm(url) == _norm(home) and not it.get("parent"):
            continue  # the main page itself
        modules.append({
            "label": label,
            "parent": (redact_text(it.get("parent")) or None) if it.get("parent") else None,
            "url": redact_url(url) if url else None,
            "selector": it.get("selector"),
        })
    return {
        "home_url": redact_url(home),
        "modules": modules,
        "skipped": skipped[:30],
        "menus_expanded": expanded_count,
    }


def to_prompt(discovery: Dict[str, Any], limit: int = 120) -> str:
    """Compact text of discovered navigation for the AI planner."""
    lines = []
    for m in discovery.get("modules", [])[:limit]:
        name = f"{m['parent']} > {m['label']}" if m.get("parent") else m["label"]
        lines.append(f"- {name} :: selector={m.get('selector')} url={m.get('url')}")
    return "\n".join(lines)


def build_sweep_cases(discovery: Dict[str, Any], max_modules: Optional[int] = None,
                      max_clicks: Optional[int] = None) -> List[Dict[str, Any]]:
    """One test case per discovered module (same shape as validated planner output)."""
    max_modules = max_modules or settings.explore_max_modules
    max_clicks = max_clicks if max_clicks is not None else settings.explore_max_clicks
    home = discovery["home_url"]
    cases = []
    for m in discovery.get("modules", [])[:max_modules]:
        name = f"{m['parent']} › {m['label']}" if m.get("parent") else m["label"]
        cases.append({
            "title": f"{name}: opens and works without server errors"[:255],
            "description": (f"From the main page, open '{name}', click its tabs and safe buttons, and check that "
                            "no request returns HTTP 5xx and no error page is shown."),
            "preconditions": "Logged in, if the site needs it (the run uses the browser you have open).",
            "test_data": "",
            "test_category": "navigation",
            "priority": "high",
            "expected_result": "The module opens; no HTTP 5xx responses, failed requests or error pages.",
            "steps": [
                {
                    "action_type": "visit_module",
                    "selector": m.get("selector"),
                    "value": {"label": name, "url": m.get("url"), "home": home, "click_inside": max_clicks > 0,
                              "max_clicks": max_clicks},
                    "expected_result": f"'{name}' opens",
                },
                {
                    "action_type": "assert_no_server_errors",
                    "selector": None,
                    "value": None,
                    "expected_result": "No HTTP 5xx, failed requests or error pages",
                },
            ],
        })
    return cases


# ----------------------------------------------------------------- execution


def _check(ctx, net_mark: int, con_mark: int, err_mark: int, label: str, home: str,
           baseline_phrases: set, text: str) -> Dict[str, Any]:
    new_net = ctx.network_logs[net_mark:]
    server = [r for r in new_net if r["type"] == "response" and r.get("status", 0) >= 500]
    client = [r for r in new_net if r["type"] == "response" and 400 <= r.get("status", 0) < 500
              and r.get("resource_type") in ("xhr", "fetch", "document")]
    failed = [r for r in new_net if r["type"] == "failed" and r.get("resource_type") in ("xhr", "fetch", "document")
              and _same_site(r["url"], home)]
    console = [c["text"][:200] for c in ctx.console_logs[con_mark:] if c["type"] == "error"]
    console += [e[:200] for e in ctx.page_errors[err_mark:]]
    phrases = sorted(_error_phrases(text) - baseline_phrases)
    return {
        "label": label,
        "url": redact_url(ctx.page.url),
        "server_errors": [{"method": r.get("method"), "url": r["url"], "status": r["status"]} for r in server][:10],
        "failed_requests": [{"method": r.get("method"), "url": r["url"], "error": r.get("error", "")} for r in failed][:10],
        "client_errors": [{"method": r.get("method"), "url": r["url"], "status": r["status"]} for r in client][:10],
        "console_errors": console[:5],
        "error_text": phrases[:5],
    }


async def _body_text(page) -> str:
    try:
        return await page.evaluate(_BODY_TEXT_JS)
    except Exception:
        return ""


async def _settle(ctx, max_ms: int) -> None:
    if ctx.handle is not None:
        await ctx.handle.wait_for_idle(max_ms=max_ms)
    else:
        try:
            await ctx.page.wait_for_load_state("networkidle", timeout=max_ms)
        except Exception:
            pass


async def _close_new_tabs(ctx, pages_before: list) -> List[str]:
    """Check and close tabs opened by the last click; return their URLs."""
    if ctx.handle is None:
        return []
    opened = []
    for p in list(ctx.handle.context.pages):
        if p in pages_before or p.is_closed():
            continue
        try:
            await p.wait_for_load_state("domcontentloaded", timeout=8000)
        except Exception:
            pass
        await _settle(ctx, 4000)
        opened.append(redact_url(p.url))
        try:
            await p.close()
        except Exception:
            pass
    return opened


async def visit_module(ctx, selector: Optional[str], value: Dict[str, Any]):
    """Execute a `visit_module` step. Returns a StepOutcome (imported lazily to avoid a cycle)."""
    from app.testing.actions import PASS, ActionError, StepOutcome

    spec = value if isinstance(value, dict) else {}
    label = str(spec.get("label") or selector or spec.get("url") or "module")
    home = spec.get("home") or ctx.base_url
    url = spec.get("url")
    max_clicks = int(spec.get("max_clicks", settings.explore_max_clicks))
    records: List[Dict[str, Any]] = []
    started = time.monotonic()

    # 1. Back to the main page, as a user would before choosing the next module.
    if home and _norm(ctx.page.url) != _norm(home):
        await ctx.page.goto(home, wait_until="domcontentloaded", timeout=settings.browser_timeout)
        await _settle(ctx, 5000)

    # 2. Open the module from the menu (expanding its parent menu if needed), else by its URL.
    net, con, err = len(ctx.network_logs), len(ctx.console_logs), len(ctx.page_errors)
    baseline = _error_phrases(await _body_text(ctx.page))
    target = await _visible_match(ctx.page, selector, 1200) if selector else None
    if target is None and selector and spec.get("parent"):
        parent = await _visible_match(ctx.page, f'text="{spec["parent"]}"', 500)
        if parent is not None:
            await parent.click(timeout=2000)
            await _settle(ctx, 1500)
            target = await _visible_match(ctx.page, selector, 1000)
    opened_by = None
    if target is not None:
        pages_before = list(ctx.handle.context.pages) if ctx.handle else []
        await target.click(timeout=settings.action_timeout)
        opened_by = "menu click"
        await _settle(ctx, 8000)
        await _close_new_tabs(ctx, pages_before)
    elif url:
        await ctx.page.goto(url, wait_until="domcontentloaded", timeout=settings.browser_timeout)
        opened_by = "its URL (menu item not visible)"
        await _settle(ctx, 8000)
    else:
        raise ActionError(f"Could not find '{label}' in the menu")
    open_ms = int((time.monotonic() - started) * 1000)
    rec = _check(ctx, net, con, err, f"Open {label}", home, baseline, await _body_text(ctx.page))
    rec["ms"] = open_ms
    records.append(rec)
    module_url = ctx.page.url
    _report(ctx, rec)

    # 3. Click the module's tabs and safe buttons, one at a time.
    skipped: List[str] = []
    clicked = 0
    click_failures = 0
    safe_found = 0
    if spec.get("click_inside", True) and max_clicks > 0:
        found = await ctx.page.evaluate(_PAGE_CLICKABLES_JS, {"maxItems": 80})
        queue = []
        for it in found:
            name = (it.get("label") or "").strip()
            if safe_to_click(name, it["kind"], it.get("type", "")):
                if it["kind"] == "tab" and it.get("selected"):
                    continue  # already showing
                queue.append(it)
            elif name:
                skipped.append(name[:40])
        safe_found = len({(it["kind"], (it.get("label") or it["kind"]).strip()[:60].lower()) for it in queue})
        done_labels = set()
        for it in queue:
            if clicked >= max_clicks or ctx.should_stop():
                break
            name = (it.get("label") or it["kind"]).strip()[:60]
            key = (it["kind"], name.lower())
            if key in done_labels:
                continue
            done_labels.add(key)
            if _norm(ctx.page.url) != _norm(module_url):
                try:
                    await ctx.page.goto(module_url, wait_until="domcontentloaded", timeout=settings.browser_timeout)
                    await _settle(ctx, 5000)
                except Exception:
                    break
            loc = ctx.page.locator(f'[data-tp-click="{it["id"]}"]')
            if not await loc.count():
                # The page re-rendered: find the same control again by its text.
                again = await ctx.page.evaluate(_PAGE_CLICKABLES_JS, {"maxItems": 80})
                match = next((x for x in again if x["kind"] == it["kind"] and (x.get("label") or "").strip()[:60] == name), None)
                if match is None:
                    continue
                loc = ctx.page.locator(f'[data-tp-click="{match["id"]}"]')
            net, con, err = len(ctx.network_logs), len(ctx.console_logs), len(ctx.page_errors)
            baseline = _error_phrases(await _body_text(ctx.page))
            pages_before = list(ctx.handle.context.pages) if ctx.handle else []
            t0 = time.monotonic()
            try:
                await loc.first.click(timeout=3000)
            except Exception as exc:
                records.append({"label": f"{label} › {name}", "url": redact_url(ctx.page.url), "server_errors": [],
                                "failed_requests": [], "client_errors": [], "console_errors": [], "error_text": [],
                                "note": f"could not click: {type(exc).__name__}"})
                click_failures += 1
                continue
            clicked += 1
            await _settle(ctx, 5000)
            new_tabs = await _close_new_tabs(ctx, pages_before)
            rec = _check(ctx, net, con, err, f"{label} › {name}", home, baseline, await _body_text(ctx.page))
            rec["ms"] = int((time.monotonic() - t0) * 1000)
            if new_tabs:
                rec["opened_tabs"] = new_tabs
            records.append(rec)
            _report(ctx, rec)
            if it["kind"] == "button":
                try:
                    await ctx.page.keyboard.press("Escape")  # close a dialog the button may have opened
                except Exception:
                    pass

    server = [e for r in records for e in r["server_errors"]]
    failed = [e for r in records for e in r["failed_requests"]]
    texts = [(r["label"], t) for r in records for t in r["error_text"]]
    ctx.findings.extend(
        {"label": r["label"], "server_errors": r["server_errors"], "failed_requests": r["failed_requests"],
         "error_text": r["error_text"]}
        for r in records if r["server_errors"] or r["failed_requests"] or r["error_text"]
    )
    summary = [f"Opened '{label}' by {opened_by} ({open_ms / 1000:.1f}s)."]
    summary.append(f"Clicked {clicked} tab(s)/button(s) inside it." if spec.get("click_inside", True) else "")
    if server or failed or texts:
        summary.append(f"Found {len(server)} server error(s), {len(failed)} failed request(s), "
                       f"{len(texts)} error message(s) on screen.")
    else:
        summary.append("No server errors.")
    if skipped:
        summary.append(f"Not clicked (could change data): {', '.join(sorted(set(skipped))[:8])}"
                       + ("…" if len(set(skipped)) > 8 else "") + ".")
    return StepOutcome(
        status=PASS,
        actual=" ".join(s for s in summary if s),
        measured={"module": label, "url": redact_url(module_url), "opened_by": opened_by, "clicked": clicked,
                  "safe_found": safe_found, "click_failures": click_failures, "checks": records[:40], "not_clicked": sorted(set(skipped))[:30]},
    )


def _report(ctx, rec: Dict[str, Any]) -> None:
    """Tell the chat as soon as a problem is seen, so the tester does not wait for the end."""
    problems = []
    for e in rec["server_errors"][:3]:
        problems.append(f"{e['method']} {e['url']} → HTTP {e['status']}")
    for e in rec["failed_requests"][:2]:
        problems.append(f"{e['method']} {e['url']} failed ({e['error'] or 'no response'})")
    for t in rec["error_text"][:2]:
        problems.append(f"page shows “{t}”")
    if problems:
        ctx.notify("agent_message", {"text": f"Problem in {rec['label']}: " + "; ".join(problems)})

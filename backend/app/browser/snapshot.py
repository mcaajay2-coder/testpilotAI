"""Page snapshot for the AI planner: what is on the page, never what was typed.

The planner writes better steps when it can see the page's real form fields and
buttons instead of guessing selectors. The snapshot lists visible interactive
elements with a selector that is unique on the page, plus headings and visible
alert/error text.

Rules:
- Input values are never read, so typed passwords or personal data cannot leak.
- All page text is redacted and truncated. It is untrusted website content: the
  planner prompt labels it as data and tells the model to ignore instructions in it.
"""

from __future__ import annotations

from typing import Any, Dict, List

from app.security.redaction import redact_text, redact_url

MAX_ELEMENTS = 120
MAX_SNAPSHOT_CHARS = 9000

_SNAPSHOT_JS = r"""
() => {
  const out = { title: document.title || "", url: location.href, headings: [], elements: [], alerts: [], forms: document.forms.length };
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none";
  };
  const esc = (v) => (window.CSS && CSS.escape ? CSS.escape(v) : v);
  const q = (v) => String(v).replace(/\\/g, "\\\\").replace(/"/g, '\\"');
  const text = (el) => (el.innerText || el.textContent || "").replace(/\s+/g, " ").trim().slice(0, 80);
  const unique = (sel) => { try { return document.querySelectorAll(sel).length === 1; } catch (e) { return false; } };
  const selectorFor = (el) => {
    const tag = el.tagName.toLowerCase();
    if (el.id && unique("#" + esc(el.id))) return "#" + esc(el.id);
    for (const a of ["data-testid", "data-test", "data-cy"]) {
      const v = el.getAttribute(a);
      if (v && unique(`[${a}="${q(v)}"]`)) return `[${a}="${q(v)}"]`;
    }
    for (const a of ["name", "placeholder", "aria-label"]) {
      const v = el.getAttribute(a);
      if (v && unique(`${tag}[${a}="${q(v)}"]`)) return `${tag}[${a}="${q(v)}"]`;
    }
    if (tag === "input" && el.type && unique(`input[type="${q(el.type)}"]`)) return `input[type="${q(el.type)}"]`;
    const t = text(el);
    if (t && (tag === "button" || tag === "a" || el.getAttribute("role"))) return `${tag}:has-text("${q(t.slice(0, 40))}")`;
    return null;
  };
  for (const h of document.querySelectorAll("h1, h2, h3")) {
    if (out.headings.length >= 15) break;
    if (visible(h) && text(h)) out.headings.push(text(h));
  }
  const nodes = document.querySelectorAll(
    "input, textarea, select, button, a[href], [role=button], [role=link], [role=tab], [role=checkbox], [contenteditable=true]"
  );
  for (const el of nodes) {
    if (out.elements.length >= %d) break;
    if (el.type === "hidden" || !visible(el)) continue;
    const tag = el.tagName.toLowerCase();
    const field = tag === "input" || tag === "textarea" || tag === "select";
    out.elements.push({
      tag,
      type: el.getAttribute("type"),
      selector: selectorFor(el),
      label: el.labels ? Array.from(el.labels).map(text).join(" ").slice(0, 80) : "",
      placeholder: el.getAttribute("placeholder"),
      aria_label: el.getAttribute("aria-label"),
      text: field ? "" : text(el),
      href: tag === "a" ? el.getAttribute("href") : null,
      required: !!el.required,
      disabled: !!el.disabled,
    });
  }
  // Message containers, including hidden ones: a form's result/error box is usually
  // empty and hidden until submit, and it is the right place to check the outcome.
  const alertSel = "[role=alert], [role=status], [aria-live], .error, .alert, .invalid-feedback, .error-message, .toast, " +
    "[id*=result i], [id*=error i], [id*=message i], [id*=alert i], [class*=message i], [class*=feedback i]";
  const seen = new Set();
  for (const a of document.querySelectorAll(alertSel)) {
    if (out.alerts.length >= 15) break;
    if (seen.has(a) || ["INPUT", "BUTTON", "SCRIPT", "STYLE"].includes(a.tagName)) continue;
    seen.add(a);
    const sel = selectorFor(a);
    if (!sel) continue;
    out.alerts.push({ selector: sel, text: text(a), visible: visible(a) });
  }
  return out;
}
""".replace("%d", str(MAX_ELEMENTS))


async def capture(page) -> Dict[str, Any]:
    """Collect the snapshot from a live Playwright page."""
    raw = await page.evaluate(_SNAPSHOT_JS)
    return sanitize(raw)


def _clean(value: Any, limit: int = 80) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    return (redact_text(str(value)) or "")[:limit]


def sanitize(raw: Dict[str, Any]) -> Dict[str, Any]:
    elements: List[Dict[str, Any]] = []
    for el in (raw.get("elements") or [])[:MAX_ELEMENTS]:
        elements.append({k: _clean(v, 120 if k == "selector" else 80) for k, v in el.items()})
    return {
        "title": _clean(raw.get("title"), 150),
        "url": redact_url(str(raw.get("url") or "")),
        "headings": [_clean(h) for h in (raw.get("headings") or [])[:15]],
        "elements": elements,
        "alerts": [{"selector": _clean(a.get("selector"), 120), "text": _clean(a.get("text")),
                    "visible": bool(a.get("visible"))}
                   for a in (raw.get("alerts") or [])[:15]],
        "forms": int(raw.get("forms") or 0),
    }


def to_prompt(snapshot: Dict[str, Any]) -> str:
    """Compact text form of the snapshot for the model."""
    lines = [f"Title: {snapshot.get('title')}", f"URL: {snapshot.get('url')}", f"Forms: {snapshot.get('forms')}"]
    if snapshot.get("headings"):
        lines.append("Headings: " + " | ".join(snapshot["headings"]))
    lines.append("Interactive elements (selector, then what it is):")
    for el in snapshot.get("elements", []):
        parts = [el.get("tag") or ""]
        if el.get("type"):
            parts.append(f"type={el['type']}")
        for key in ("label", "placeholder", "aria_label", "text", "href"):
            if el.get(key):
                parts.append(f'{key}="{el[key]}"')
        if el.get("required"):
            parts.append("required")
        if el.get("disabled"):
            parts.append("disabled")
        lines.append(f"- {el.get('selector') or '(no unique selector)'} :: {' '.join(parts)}")
    if snapshot.get("alerts"):
        lines.append("Message/result containers (where outcomes such as errors usually appear):")
        for alert in snapshot["alerts"]:
            state = "visible" if alert.get("visible") else "hidden now"
            shown = f' text="{alert["text"]}"' if alert.get("text") else " (empty)"
            lines.append(f"- {alert.get('selector')} :: {state}{shown}")
    text = "\n".join(lines)
    return text[:MAX_SNAPSHOT_CHARS]

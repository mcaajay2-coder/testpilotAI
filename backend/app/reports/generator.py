"""Execution report generation (JSON and HTML).

Numbers come only from recorded execution data. Pass rate is computed over
executed cases (PASS + FAIL + BLOCKED + INCONCLUSIVE); SKIPPED cases are
excluded. Screenshots are embedded in the HTML so the file stays readable when
downloaded without the platform's authentication.
"""

from __future__ import annotations

import base64
import html
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

STATUSES = ("PASS", "FAIL", "BLOCKED", "SKIPPED", "INCONCLUSIVE")

LIMITATIONS = [
    "Browser execution is headless Chromium unless BROWSER_HEADLESS=false; visual results reflect that browser only.",
    "Alignment and overflow checks use measured CSS pixels; no design baseline was compared, so they are not design-approved verdicts.",
    "Duplicate-submission checks are UI-level (success messages and network responses). Backend record counts are not verified unless a data source is configured.",
    "Accessibility checks cover label association only, not a full WCAG audit (axe-core integration is planned).",
    "Only the test cases listed in this session were executed; untested areas are not covered by this report.",
]


def _pass_rate(counts: Counter) -> Optional[float]:
    executed = sum(counts[s] for s in ("PASS", "FAIL", "BLOCKED", "INCONCLUSIVE"))
    if executed == 0:
        return None
    return round(100.0 * counts["PASS"] / executed, 1)


def build_report_data(
    *,
    report_id: str,
    project: Dict[str, Any],
    session: Dict[str, Any],
    cases: List[Dict[str, Any]],
    bugs: List[Dict[str, Any]],
    environment: Dict[str, Any],
    started_at: Optional[datetime],
    completed_at: Optional[datetime],
) -> Dict[str, Any]:
    counts = Counter(c["status"] for c in cases)
    total = len(cases)
    duration_ms = None
    if started_at and completed_at:
        # Database round-trips (SQLite) return naive datetimes; both values are UTC.
        started_utc = started_at if started_at.tzinfo else started_at.replace(tzinfo=timezone.utc)
        completed_utc = completed_at if completed_at.tzinfo else completed_at.replace(tzinfo=timezone.utc)
        duration_ms = int((completed_utc - started_utc).total_seconds() * 1000)
    pass_rate = _pass_rate(counts)
    confirmed = [b for b in bugs if b["bug_type"] == "confirmed_defect"]
    suspected = [b for b in bugs if b["bug_type"] == "suspected_defect"]
    summary = (
        f"{total} test case(s) executed against {session['target_url']}: "
        f"{counts['PASS']} passed, {counts['FAIL']} failed, {counts['BLOCKED']} blocked, "
        f"{counts['INCONCLUSIVE']} inconclusive, {counts['SKIPPED']} skipped. "
        f"{len(confirmed)} confirmed defect(s) and {len(suspected)} suspected defect(s) recorded."
    )
    recommendations = []
    for bug in bugs:
        recommendations.append(f"{bug['bug_id']} ({bug['severity']}, {bug['bug_type'].replace('_', ' ')}): {bug['suggested_fix']}")
    if counts["INCONCLUSIVE"]:
        recommendations.append("Re-run inconclusive cases after checking the environment (target reachability, timeouts).")
    return {
        "report_id": report_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "title": f"Execution report - {project['name']}",
        "executive_summary": summary,
        "project": project,
        "session": session,
        "testing_objective": session.get("instruction") or "Execution of selected test cases",
        "environment": environment,
        "execution": {
            "started_at": started_at.isoformat() if started_at else None,
            "completed_at": completed_at.isoformat() if completed_at else None,
            "duration_ms": duration_ms,
        },
        "totals": {
            "total_test_cases": total,
            "passed": counts["PASS"],
            "failed": counts["FAIL"],
            "skipped": counts["SKIPPED"],
            "blocked": counts["BLOCKED"],
            "inconclusive": counts["INCONCLUSIVE"],
            "pass_rate": pass_rate,
            "pass_rate_basis": "PASS / (PASS + FAIL + BLOCKED + INCONCLUSIVE)",
        },
        "test_cases": cases,
        "bugs": bugs,
        "limitations": LIMITATIONS,
        "recommendations": recommendations,
    }


def write_json(data: Dict[str, Any], base_path: Path) -> Path:
    path = base_path.with_suffix(".json")
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    return path


def _img_tag(artifact_dir: Path, name: str) -> str:
    file_path = artifact_dir / name
    if not file_path.exists():
        return f"<p class='muted'>Screenshot {html.escape(name)} is missing from storage.</p>"
    encoded = base64.b64encode(file_path.read_bytes()).decode("ascii")
    return f"<img alt='Evidence {html.escape(name)}' src='data:image/png;base64,{encoded}'>"


def _badge(status: str) -> str:
    colours = {
        "PASS": "#166534;background:#dcfce7",
        "FAIL": "#991b1b;background:#fee2e2",
        "BLOCKED": "#854d0e;background:#fef9c3",
        "SKIPPED": "#374151;background:#e5e7eb",
        "INCONCLUSIVE": "#1e40af;background:#dbeafe",
    }
    style = colours.get(status, "#374151;background:#e5e7eb")
    return f"<span class='badge' style='color:{style}'>{html.escape(status)}</span>"


def write_html(data: Dict[str, Any], base_path: Path, artifact_dir: Path) -> Path:
    e = html.escape
    t = data["totals"]
    rows = []
    for case in data["test_cases"]:
        step_rows = []
        for step in case["steps"]:
            evidence = "".join(_img_tag(artifact_dir, n) for n in step.get("evidence", []))
            step_rows.append(
                "<tr>"
                f"<td>{step['step_number']}</td><td>{e(step['action_type'])}</td>"
                f"<td><code>{e(str(step.get('selector') or ''))}</code></td>"
                f"<td>{e(step.get('expected') or '')}</td>"
                f"<td>{e(step.get('actual') or '')}</td>"
                f"<td>{_badge(step['status'])}</td>"
                f"<td>{step.get('duration_ms', 0)} ms</td></tr>"
                + (f"<tr><td colspan='7'>{evidence}</td></tr>" if evidence else "")
            )
        rows.append(
            f"<section class='case'><h3>{e(case['test_case_id'])} - {e(case['title'])} {_badge(case['status'])}</h3>"
            f"<p class='muted'>Category: {e(case['test_category'])} · Priority: {e(case['priority'])} · "
            f"Expected: {e(case.get('expected_result') or '')}</p>"
            f"<p>Actual: {e(case.get('actual_result') or '')}</p>"
            "<table><thead><tr><th>#</th><th>Action</th><th>Selector</th><th>Expected</th>"
            "<th>Actual</th><th>Status</th><th>Duration</th></tr></thead>"
            f"<tbody>{''.join(step_rows)}</tbody></table></section>"
        )
    bug_rows = "".join(
        f"<tr><td>{e(b['bug_id'])}</td><td>{e(b['title'])}</td><td>{e(b['severity'])}</td>"
        f"<td>{e(b['bug_type'].replace('_', ' '))}</td><td>{e(b['confidence_level'])}</td>"
        f"<td>{e(b['actual_behavior'])}</td></tr>"
        for b in data["bugs"]
    ) or "<tr><td colspan='6'>No bugs recorded.</td></tr>"
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(data['title'])}</title>
<style>
body{{font-family:system-ui,Segoe UI,Roboto,sans-serif;margin:2rem;color:#111827;max-width:1200px}}
h1{{margin-bottom:.25rem}} .muted{{color:#6b7280;font-size:.9rem}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:.75rem;margin:1rem 0}}
.stat{{border:1px solid #e5e7eb;border-radius:8px;padding:.75rem}} .stat b{{display:block;font-size:1.5rem}}
table{{border-collapse:collapse;width:100%;margin:.5rem 0 1.5rem}} th,td{{border:1px solid #e5e7eb;padding:.4rem .5rem;text-align:left;vertical-align:top;font-size:.9rem}}
th{{background:#f9fafb}} .badge{{padding:.15rem .5rem;border-radius:999px;font-weight:600;font-size:.8rem}}
img{{max-width:100%;border:1px solid #e5e7eb;border-radius:6px;margin:.5rem 0}} code{{font-size:.85rem}}
section.case{{border-top:2px solid #e5e7eb;padding-top:1rem;margin-top:1.5rem}}
</style></head><body>
<h1>{e(data['title'])}</h1>
<p class="muted">Report {e(data['report_id'])} · Generated {e(data['generated_at'])} · Target {e(data['session']['target_url'])}</p>
<h2>Executive summary</h2><p>{e(data['executive_summary'])}</p>
<div class="grid">
<div class="stat">Total<b>{t['total_test_cases']}</b></div>
<div class="stat">Passed<b>{t['passed']}</b></div>
<div class="stat">Failed<b>{t['failed']}</b></div>
<div class="stat">Blocked<b>{t['blocked']}</b></div>
<div class="stat">Inconclusive<b>{t['inconclusive']}</b></div>
<div class="stat">Skipped<b>{t['skipped']}</b></div>
<div class="stat">Pass rate<b>{'n/a' if t['pass_rate'] is None else str(t['pass_rate']) + '%'}</b></div>
</div>
<p class="muted">Pass rate basis: {e(t['pass_rate_basis'])}. Duration: {data['execution']['duration_ms'] or 0} ms.</p>
<h2>Test environment</h2><p>{e(json.dumps(data['environment']))}</p>
<h2>Bugs</h2>
<table><thead><tr><th>ID</th><th>Title</th><th>Severity</th><th>Type</th><th>Confidence</th><th>Actual behaviour</th></tr></thead>
<tbody>{bug_rows}</tbody></table>
<h2>Test case results</h2>
{''.join(rows) or '<p>No test cases were executed.</p>'}
<h2>Recommendations</h2><ul>{''.join(f'<li>{e(r)}</li>' for r in data['recommendations']) or '<li>No recommendations.</li>'}</ul>
<h2>Limitations</h2><ul>{''.join(f'<li>{e(l)}</li>' for l in data['limitations'])}</ul>
</body></html>"""
    path = base_path.with_suffix(".html")
    path.write_text(page, encoding="utf-8")
    return path

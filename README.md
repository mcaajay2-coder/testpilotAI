# TestPilot AI

Authorized website testing with natural-language instructions. Phase 1 (MVP) is implemented: projects, test cases, sessions that drive a real Chromium browser, deterministic assertions, bug reports, HTML/JSON reports, and an AI planner that works with NVIDIA NIM or Groq keys.

## Status

| Area | Status |
|---|---|
| Auth (register, login, JWT, DB-backed) | Implemented, tested |
| Organization isolation (404 across orgs) | Implemented, tested |
| Projects, test cases (CRUD, validation, Playwright export) | Implemented, tested |
| Sessions: start, pause, resume, stop, manual takeover, approvals | Implemented, tested (pause/stop e2e) |
| Browser execution (Playwright Chromium, isolated context per session) | Implemented, verified against demo site |
| Assertions: visibility, text, URL, count, enabled, input value, validity, label, CSS, alignment, overflow, console, network | Implemented, verified |
| Repeated click (exact count, per-attempt record, duplicate evidence) | Implemented, verified |
| Bugs (confirmed vs suspected) and HTML/JSON reports with embedded screenshots | Implemented, verified |
| Persisted events, WebSocket with replay by sequence number (token sent in the first message, not the URL) | Implemented, tested |
| Interactive live browser (click, type, paste, scroll, address bar; stays open between runs; off-domain navigation blocked) | Implemented, tested (pytest + UI run) |
| Chat → page snapshot → AI plan → run in the open browser; secrets sent to the AI only as placeholders | Implemented; UI-tested with live NVIDIA (`nvidia/nemotron-3.5-super-vl-120b-a12b`) on the demo site |
| Test cases from a plain-language description | Implemented; UI-tested with live NVIDIA |
| Module sweep ("check all modules for error 500"): reads the real menu incl. collapsed sub-menus, opens each module from the main page, clicks its tabs and safe buttons, records HTTP 5xx / failed requests / error pages and which click caused them, follows links that open a new tab | Implemented; tested (pytest + UI run) on a test ERP site. **Not yet run on a real customer app.** |
| Task check after every run: cases that could not be checked (element not found, page stuck) are retried once from the start page; a step that hangs is stopped by a watchdog (`STEP_WATCHDOG_SECONDS`, default 60); the chat then says whether the task is complete, what was not checked and why, and for a sweep how many modules opened and which ones had more tabs/buttons than were clicked. With an AI provider set, the AI also says whether the request was fully covered (shown as its opinion; results always come from the browser) | Implemented; tested (pytest) |
| Live view via Chromium screencast (frames only when the page changes, up to 10 fps) | Implemented; UI-tested |
| Demo website: 9 planted defects detected, 3 controls pass | Verified end-to-end (pytest + UI run) |
| AI planner and provider router | Implemented; verified against live NVIDIA NIM. **Groq not verified against a live key.** |
| Secret redaction (passwords, tokens, keys, URL credentials) | Implemented, tested |
| SSRF policy (metadata endpoints, non-http schemes, domain allowlist) | Implemented, tested |
| Alembic migration (24 tables, upgrade and downgrade checked on SQLite) | Implemented |
| Live noVNC browser view | **Not verified.** Requires the Docker browser worker, which could not run here (Docker Desktop was not running). Without it the workspace streams JPEG frames of the real browser (~1 fps). |
| Docker Compose stack | **Not verified** in this environment |
| PDF and Excel reports | Not implemented (returns 501) — Phase 2 |
| Firefox and WebKit | Not implemented — Phase 2 |
| Visual baseline comparison, axe-core accessibility scan | Not implemented — Phase 2 |
| Teams, RBAC beyond owner/org, Jira/GitHub, scheduling | Phase 3 |

## Run it locally (Windows, Linux or macOS)

Requirements: Python 3.11+, Node.js 18+, and Playwright's Chromium (`python -m playwright install chromium`).

```bash
# 1. Backend
cd backend
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
python -m playwright install chromium
set DATABASE_URL=sqlite:///./testpilot.db   # Linux/macOS: export ...
uvicorn app.main:app --port 8000

# 2. Frontend (new terminal)
cd frontend
npm install
npm run dev                        # http://localhost:5175

# 3. Demo website (new terminal)
cd demo-website
python -m http.server 8001         # http://localhost:8001
```

Then open http://localhost:5175, register, go to **Projects**, create a project with target `http://localhost:8001`, click **Load demo suite**, then **New Session** → select the test cases → **Create session** → **Start**. The demo has controlled defects, so the defect cases are expected to FAIL.

Tests:

```bash
cd backend
python -m pytest -q          # 60 tests; the e2e tests drive real Chromium (~70 s)
```

Frontend type check and build: `npx tsc --noEmit` and `npx vite build` in `frontend/`.

## Using the agent (live browser + chat)

1. **Add an AI key:** sidebar → **AI Settings** → pick NVIDIA NIM or Groq → paste the key → **Add provider** → **Test**. Test sends a real chat request, fixes a model name that is missing its prefix (NVIDIA ids look like `nvidia/...`), and lists the models your key can use; click one to switch. You can also set `NVIDIA_API_KEY` or `GROQ_API_KEY` in `.env`.
2. **Open the browser:** **New Session** → **Live browser + chat** → **Open live browser**.
3. **Go to the page you want:** click, type, paste (Ctrl+V), scroll and press keys on the page; use the address bar, back, forward and reload. Log in by hand if needed. Navigation outside the project's allowed domains is blocked.
4. **Chat:** paste what to test and press **Send** (Enter). The agent reads the fields and buttons on the current page, writes test cases with its real selectors, and runs them in the same browser. Verdicts appear in the chat; the browser stays open for the next instruction.
5. **Check every module:** log in, open the app's main page, and send e.g. *"check all the modules and sub-modules for error 500"*. The agent reads the real menu (opening collapsed menus), makes one test case per module, and for each: goes back to the main page, opens the module, clicks its tabs and safe buttons (up to `EXPLORE_MAX_CLICKS`, default 12), and records every HTTP 5xx response (including background API calls), failed request and error page, saying which click caused it. Problems appear in the chat as they are found. Buttons whose text suggests a change (save, delete, submit, approve, pay, send, logout, …) are never clicked; they are listed as "not clicked". No AI key is needed for this.
6. **Take over** during a run to use the page yourself; **Release control** hands it back.

Credentials typed in chat as `password: …`, `password -- …` or `otp: …` are sent to the AI only as `{{SECRET_n}}` placeholders, shown as `[REDACTED]` in the chat log, and filled back in locally when the steps run.

**Test Cases → New Test Case → Describe it (AI)** writes test cases from a plain-language description; **Write steps (JSON)** is the manual editor. Without a key, chat replies with the reason and saved test cases still run.

## Configuration

Copy `.env.example` to `.env`. Variables are read by `backend/app/core/config.py`. Provider keys can also be added in **AI Settings**, where they are stored encrypted and shown masked. Never commit `.env`.

Set `ALLOW_PRIVATE_TARGETS=false` in any environment that must not test private addresses. Set a real `SECRET_KEY` and `ENCRYPTION_KEY`.

## Architecture (as built)

- `backend/app/api/` — REST routes (auth, projects, test cases, sessions, bugs, reports, providers) and the WebSocket.
- `backend/app/agents/workflow.py` — LangGraph graph per session: `prepare → approvals → run_case (loop) → finalize`.
- `backend/app/services/runner.py` — owns a background event loop for Playwright; pause, takeover, stop and approvals are flags/futures on that loop.
- `backend/app/testing/actions.py` — the action vocabulary, validation and deterministic execution. Shared by the AI planner, the runner and the exporter.
- `backend/app/services/ai_planner.py` — sends only the instruction and URL to the model; validates the JSON, the actions, and that navigation stays on the target host.
- `backend/app/services/providers.py` — encrypted keys, masking, router with priorities and fallback, env-key fallback for NVIDIA/Groq.
- `backend/app/security/` — URL policy (SSRF) and redaction.
- `backend/app/reports/generator.py` — JSON and HTML reports; the HTML embeds screenshots so it works when downloaded.
- `frontend/src/pages/Workspace.tsx` — the live view. It reads persisted events and the session API; nothing is simulated.

## Known limitations

- Phase 1 uses deterministic actions. The LLM plans test cases from one snapshot of the current page but does not choose browser actions step by step (no Observe–Plan–Act loop yet).
- The planner sees the page before the test, not after, so it does not know the exact wording of messages shown after a submit. It checks a few likely phrases in the page's message container; a FAIL may mean different wording, and the step result quotes what the page actually said.
- Groq has not been run against a live key here.
- Module sweep: it clicks only tabs and buttons whose text looks safe, so a 500 that only happens after submitting a form is not found. Menus built in ways the explorer does not recognise (e.g. canvas menus, items without text) may be missed; the chat lists the modules it found, so check that list. Modules beyond `EXPLORE_MAX_MODULES` (default 80) are not tested.
- Task check: a retry happens once per case, and only for cases that could not be checked. FAIL and BLOCKED results are never retried. The AI review only says what the request asked for that no test covered; it does not run those tests by itself.
- The live view is a JPEG screencast (frames when the page changes), not video. Off-domain navigation is detected after it starts and the page is sent back.
- Duplicate-submission detection is UI-level (success messages and network responses). Backend record counts are not verified, so duplicates are reported as *suspected* defects.
- Accessibility checks cover label association only.
- Only SQLite has been exercised. PostgreSQL and Redis are configured in `docker-compose.yml` but were not run.
- Sessions run in one API process. There is no worker queue yet (Celery is Phase 3).
- The demo site's "reset" is a page reload; it has no server-side state to reset.

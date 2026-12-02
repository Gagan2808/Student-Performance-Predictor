# AI Brain: personal study assistant (add-on)

The AI Brain is a chatbot inside the Student Platform. Students ask questions in **English, हिन्दी (Hindi) or
Hinglish**, and it explains concepts, solves problems step by step and suggests how to study. It is an **add-on**:
it has its own code, its own API routes and its own database tables, and the existing features work exactly as
before.

```
 Browser ── #/ai page (static/js/ai.js, css/ai.css) ──► /api/ai/... (routers/ai.py)
                                                          │  login, CSRF check and rate limiter: the platform's own
                                                          ▼
                                          ai_brain package (src/ai_brain/)
                                          ├─ language.py  Hindi / Hinglish / English detection
                                          ├─ brain.py     prompt, provider order, fallback
                                          └─ providers.py Claude (cloud) ─┐ first choice when a key is set
                                                          Ollama (local) ─┘ offline fallback
                                          optional memory ──► new tables ai_preferences, ai_conversations,
                                                              ai_messages, ai_memories
```

## Setting it up

The AI Brain needs a real language model. **Without one it shows "isn't set up yet" and the steps below. It never
shows invented answers.** Choose one or both:

### A. Local and free, works offline: Ollama

1. Install Ollama on the computer that runs the platform: <https://ollama.com/download> (Windows, macOS, Linux).
2. Download a model in a terminal (CMD on Windows). Bigger models answer better but need more memory:
   ```
   ollama pull llama3.2          # about 2 GB, runs on most laptops
   ollama pull qwen2.5:7b        # about 5 GB, better at Hindi; needs 8 GB+ RAM
   ```
3. Restart the platform (`restart.bat` / `./restart.sh`). Ollama is found automatically at
   `http://127.0.0.1:11434`, and the first installed model is used.

Optional `.env` settings: `AI_OLLAMA_MODEL=qwen2.5:7b` to choose the model, and
`AI_OLLAMA_URL=http://192.168.1.20:11434` if Ollama runs on another computer in the school network. In that case,
start Ollama there with `OLLAMA_HOST=0.0.0.0`.
Answers from a local model stay on your own computers. On an ordinary laptop a reply can take 10–60 seconds.

### B. Cloud: Claude (Anthropic)

1. Create an API key at <https://console.anthropic.com> (needs an account with billing).
2. Add it to `.env` (never commit `.env`), or to the host's environment settings (on Render: *Environment*), then restart:
   ```
   ANTHROPIC_API_KEY=sk-ant-...
   ```
The default model is `claude-opus-5-5` (`AI_CLAUDE_MODEL` changes it). `AI_CLAUDE_EFFORT=low|medium|high` trades
answer depth against speed and cost. Students' messages are sent to Anthropic's API. Each student is limited to
`AI_MAX_REQUESTS_PER_MINUTE` (default 10) and `AI_MAX_REQUESTS_PER_DAY` (default 200) messages to protect the
server and your bill.
If Claude declines a request for safety reasons, the API automatically retries it on a suitable fallback model
(the server-side `fallbacks` option). If that also declines, the student sees a polite refusal.

### Both

With `AI_PROVIDER=auto` (default), Claude answers first. If the internet or Claude is unavailable, **Ollama takes
over automatically**, and the student sees "Answered by Ollama because the first choice was unavailable."
`AI_PROVIDER=ollama` or `claude` forces one. `AI_PROVIDER=off` switches the AI Brain off.

### Checking the connection

Open **AI Brain** (`#/ai`). The top line shows *Connected* with the provider and model, or *Not set up*.
Administrators see what was checked and why it failed (for example "Ollama isn't running at …") and a
**Check again** button. Students only see "ask your administrator". The status is re-checked every 30 seconds
and after every failed answer.

## Using it (students)

* **AI Brain** in the top menu. Administrators open it at `/#/ai`: it isn't in their menu, which is already full.
* Type a question and press **Enter** (Shift+Enter for a new line). Starter questions are offered.
* **Language:** replies follow the language of each message: Devanagari Hindi gets Hindi, Hinglish gets Hinglish
  in Roman letters, English gets English. *Reply language* in Settings can fix one language.
* **Context:** the conversation so far (last 20 messages) is sent with each question, so follow-ups work.
* **Remember me** (off by default): saves chats to the account (*Saved chats*, reopen or delete them), uses the
  student's **Memory** notes (preferences, instructions, facts about themselves) and the topics of recent chats.
  Add notes in the Memory box, or type `/remember …` in the chat. With it off, nothing is stored on the server: the
  chat lives in the open page only.
* **Let the AI see my latest prediction** (off by default): adds the student's latest prediction and the
  platform's what-if numbers, for personal advice ("How can I improve my score?").
* **Delete all my AI Brain data** removes the student's chats, notes and AI settings, and nothing else.
  Deleting the account also deletes all of its AI data (database cascade).
* In the Android app's **on-phone mode** the page explains that the AI Brain needs a school server. It doesn't run
  inside the phone app.

## Safety and permissions

| Rule | How it's enforced |
|---|---|
| Never deletes files, runs commands or changes settings or records | The model is given **no tools**: it can only return text. The code calls it with a prompt and shows the reply as plain text. There is no path from a reply to a command, file, setting or database change. The prompt also tells it to say so if asked. |
| Doesn't touch existing data | The AI routes write only to the four new `ai_*` tables. A test runs chats such as "Delete my account" and "rm -rf" and checks that the users, predictions, settings and audit tables are unchanged. |
| Students' privacy | Every AI route requires login. Chats and notes are private (someone else's id returns 404). Memory and prediction sharing are opt-in. The prompt and the status shown to students contain no server addresses or keys. |
| Existing security | Uses the platform's own login, CSRF protection and rate limiter, unchanged. Replies are inserted as text (no HTML), under the existing Content-Security-Policy. |
| Secrets | The API key is read from the environment or `.env` only, and is never sent to the browser or written to logs. |
| Abuse and cost | Per-student limits per minute and per day; messages are limited to 4,000 characters; 50 notes and 200 saved chats per student. |

## What was added and changed

**New files:** `src/ai_brain/` (`__init__.py`, `config.py`, `language.py`, `providers.py`, `brain.py`),
`src/student_platform/ai_models.py`, `src/student_platform/routers/ai.py`, `static/js/ai.js`, `static/css/ai.css`,
`tests/test_ai_brain.py`, this guide.

**Small additions to existing files** (nothing removed or rewritten):

| File | Change |
|---|---|
| `src/student_platform/main.py` | Import and register the AI router (2 lines); `ai.js`/`ai.css` added to the file list that versions the website |
| `src/student_platform/static/js/app.js` | One menu link (students), one route, a 4-line function that loads `ai.js` when the page opens |
| `requirements.txt` | `anthropic` (official Claude SDK). Checked for conflicts in a fresh environment |
| `.env.example` | The optional `AI_*` / `ANTHROPIC_API_KEY` settings, documented |
| `tests/test_platform_apps.py` | Test-only fix: the fake APK now has fixed timestamps (the existing test failed now and then when the clock ticked between two calls) |

**Database:** four **new** tables are created automatically at start-up. No existing table or column changes, so no
migration is needed. The same works on SQLite and PostgreSQL.

## API (all require login)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/ai/status` | Connected? Which provider and model? Setup help (details for admins; `?refresh=true` re-checks) |
| POST | `/api/ai/chat` | `{message, conversation_id?, history?}` → `{reply, provider, model, language, notices, conversation_id, saved}`. 503 = not set up, 502 = no model could answer, 429 = limit |
| GET/PUT | `/api/ai/settings` | `memory_enabled`, `share_predictions`, `language` (`auto`/`en`/`hi`/`hinglish`) |
| GET/POST/DELETE | `/api/ai/memories[/{id}]` | Memory notes |
| GET/DELETE | `/api/ai/conversations[/{id}]` | Saved chats |
| DELETE | `/api/ai/data` | Delete all of this student's AI data |

## Test report

| Check | How | Result |
|---|---|---|
| Existing features unchanged | All 77 existing Python tests, unchanged except the test-only APK timestamp fix | ✅ 77/77 |
| AI Brain | 30 new tests: language detection (7 cases), prompt rules, history cleaning, config, Ollama and Claude providers (against protocol-level mocks of both HTTP APIs, using the real Claude SDK), fallback, "not configured" and "nothing running" cases, login, CSRF, privacy between students, memory on and off, `/remember`, opt-in prediction sharing, "AI never changes existing data", account deletion cascade, rate limit, validation, admin-only details | ✅ 30/30 |
| PostgreSQL | All platform and AI tests against PostgreSQL 16 | ✅ |
| Browser (Chromium) | New student → every existing page and a prediction → AI page: English, Hindi and Hinglish detection, context across messages, Shift+Enter, Remember me, saved chats after reload, notes, `/remember`, prediction sharing, delete AI data (predictions intact); phone size in dark mode with no sideways scrolling; no JavaScript errors | ✅ 24/24 |
| Not-configured state | No model running: setup steps shown, chat box hidden, admin sees the reason | ✅ |
| Menus unchanged | Header height for students and admins measured at 830–1440 px wide, before and after: identical | ✅ |
| Start-up scripts | `restart.sh`, `health-check.sh`; System Doctor 0 errors (same result as before the change) | ✅ |
| Android app | Unit tests and `assembleDebug` pass; `ai.js` and `ai.css` are in the APK; on-phone mode shows "needs a school server" (checked in Chromium with a simulated app bridge) | ✅ |
| Dependencies | Fresh virtual environment from `requirements-dev.txt`: `pip check` clean, all 107 tests pass | ✅ |
| Lint | `ruff check`, `ruff format --check`, `node --check` | ✅ |

**Not tested here, and why:**
* **A real language model.** This test machine can't download Ollama or its models (blocked network), and no Claude
  API key is available here. The integration was tested against servers that speak the exact Ollama and Claude HTTP
  protocols, with the official Claude SDK making the real requests. To confirm with a real model on your computer:
  install Ollama and `ollama pull llama3.2`, run `restart.bat`, open AI Brain, and ask one question in each
  language. The answers' quality depends on the model you choose.
* **The Android emulator.** The machine used this time has no hardware virtualisation, so the on-phone page was
  checked in a browser with a simulated app bridge instead.
* **`.bat` scripts on Windows.** Nothing in them changed; `setup.bat` installs the new `anthropic` package through
  `requirements.txt`.

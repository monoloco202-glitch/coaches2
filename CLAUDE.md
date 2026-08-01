# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Telegram bot (`python-telegram-bot` v21, async) that proxies paid coaching conversations between clients and coaches (human or AI). Clients pay per-message in tokens; the bot relays text between the two Telegram chats so neither party sees the other's contact info. Spanish (Rioplatense) is the user-facing language throughout — keep new user-facing strings in that style.

## Commands

Run all from repo root (`bot` package must be importable, i.e. cwd = repo root).

```bash
# run the bot (polling)
python -m bot.main

# tests (SQLite in-memory DB, async mode auto via pytest.ini)
pytest
pytest tests/test_proxy.py
pytest tests/test_proxy.py::test_tokens_deducted_per_message

# seed the 3 built-in AI coaches (idempotent, safe to rerun)
python -m bot.seed_ai_coaches
```

No lint/build config present (no ruff/flake8/mypy configured). `requirements.txt` has no dev extras — install it directly.

Tests never touch `.env` or a real DB: `tests/conftest.py` sets fake env vars via `os.environ.setdefault` before `bot.config.settings` is imported, and each test gets a fresh in-memory SQLite engine via the `db` fixture.

## Architecture

**Money flows through one module: `bot/db/ledger.py`.** `credit`/`debit`/`get_balance` are the only functions that touch `TokenBalance`/`TokenLedger`. Every debit writes an immutable `TokenLedger` row before mutating the balance — never bypass this with direct balance writes.

**`bot/proxy.py` (`relay_message`) is the core of the product.** Every plain-text message (see the catch-all `MessageHandler` in `bot/main.py`) goes through it, in this order:
1. resolve sender → active `Session` (one active session per user, enforced at the app level, not the DB)
2. dedupe on `(session_id, telegram_message_id)` — Telegram can redeliver
3. content-filter check (`bot/content_filter.py`) — blocks contact-info exchange *before* any token charge
4. branch: `Coach.is_ai` → `_relay_to_ai` (Anthropic call via `bot/ai_coach.py`, still debits client), else → debit + relay text as `[Name]: text` to the other party's Telegram chat, with a 50-char minimum for coach-authored messages

When touching proxy logic, preserve the ordering above — e.g. the content filter must run before the debit, or clients get charged for blocked messages.

**AI coaches are just rows, not a separate code path from the user's perspective.** `Coach.is_ai=True` + `ai_persona` text is all that distinguishes them; they're seeded via `bot/seed_ai_coaches.py` with negative `telegram_id` values (never collide with real Telegram IDs) and auto-accept session requests (no human accept/reject step, see `bot/handlers/client.py:request_session`). `bot/ai_coach.py` builds the system prompt from `_BASE_RULES` + persona, caps history to `_MAX_HISTORY` messages, and re-runs the contact-info filter on the model's *output* too (never trust the model not to leak contact info back).

**Roles are `User.role` (client/coach/admin), not Telegram-level permissions**, except the admin bootstrap: `settings.ADMIN_TELEGRAM_ID` gates `bot/handlers/admin.py` via the `@admin_only` decorator regardless of DB role. Coach approval is a state machine on `Coach.status` (pending → approved/suspended) driven by admin commands (`/aprobar`, `/rechazar`, `/suspender`); `/suspender` force-closes all of that coach's active sessions and notifies affected clients *after* the DB commit (so DB state is authoritative even if a Telegram send fails mid-loop).

**Every handler opens its own `AsyncSessionLocal()` session** (`bot/db/connection.py`) rather than sharing one across a request — sessions are short-lived, scoped to a single handler invocation.

**Payments are Stripe Checkout, reconciled out-of-band via n8n**, not directly in this bot process. `bot/payments/stripe.py` only creates the Checkout session and verifies webhook signatures; the actual token credit-on-payment and coach-pending-approval admin notification happen in n8n workflows (`n8n/workflows/payment-webhook.json`, `n8n/workflows/coach-approval-notify.json`) — check `settings.N8N_BASE_URL` and those workflow files when tracing a payment or notification issue, since the full flow isn't all in this repo.

**Config is a single pydantic-settings object** (`bot/config.py`), loaded once at import time from `.env`. `ANTHROPIC_API_KEY`/`ELEVENLABS_API_KEY` are optional (empty string default) — AI replies and TTS both degrade gracefully (canned Spanish error message / feature disabled) rather than crashing when unset.

**TTS (`bot/tts.py`) is opt-in per AI reply**, offered as an inline button (`tts:{message_id}` callback, handled in `bot/handlers/voice.py`), not sent automatically — it's pay-per-use against ElevenLabs and converts mp3→ogg/opus via `ffmpeg` if available (falls back to mp3/`send_audio` if `ffmpeg` isn't on PATH).

## Known gaps (don't assume these exist)

- `bot/handlers/help.py` advertises `/reporte` in the admin help text, but no `/reporte` handler is registered anywhere — if asked to add reporting, this is a new feature, not a bug fix.
- `DATABASE_URL` in `.env.example` is Postgres (`asyncpg`), but tests and local dev commonly use SQLite (`aiosqlite`) — the driver is whatever's in the URL scheme, both deps are in `requirements.txt`.

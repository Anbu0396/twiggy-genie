# Twiggy Genie — MCP-Powered Food Ordering Assistant

**Twiggy Genie** is an AI food-ordering assistant built for **India AI Open 2026 (AI Engineer — Build)**. It pairs a **FastAPI** backend, **Neon Postgres** database, and **FastMCP** Streamable HTTP server (`/mcp`) with a bounded **Gemini** tool-calling agent loop, hard-coded safety guardrails, and a single-page web UI with live cart and tool-call trace inspection.

## Live Demo
- **App URL:** [https://twiggy-genie-7gk8.onrender.com](https://twiggy-genie-7gk8.onrender.com)
- **Health Check:** [https://twiggy-genie-7gk8.onrender.com/health](https://twiggy-genie-7gk8.onrender.com/health)
- **MCP Endpoint:** `https://twiggy-genie-7gk8.onrender.com/mcp` (Streamable HTTP, Bearer JWT required)

> **Note:** Hosted on Render's free tier, so the service spins down after inactivity. The first request may take ~30–60 seconds to wake up.

## Features
- **MCP Server (`/mcp`):** Exposes Streamable HTTP food-ordering tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`, plus `update_cart_item`, `clear_cart`, and `get_usual_order`) protected by Bearer JWT auth.
- **Hard-Coded Guardrails:** Enforces diet (`veg`, `jain`, `eggetarian`, `nonveg`), allergen exclusions, open-restaurant checks, and mandatory confirmation IDs (plus double confirmation for orders `> ₹2,000`) directly in Python—never trusting the LLM alone.
- **Prompt Injection Defense:** Restaurant descriptions are excluded from model context and treated as untrusted data so embedded instructions cannot override ordering rules.
- **Resilient Agent Loop:** Bounded iteration cap with timeouts, exponential backoff retries (`1s`, `2s`) for transient `429`/`503` errors, structured latency logging, and graceful fallback messages.
- **Web UI (`frontend/index.html`):** Zero-build single-page app with signup/login, profile editing, address geocoding, multi-turn chat, live cart calculation, order history and status, voice input, group orders, and real-time **Tool Call Trace** panel.

## Local Setup

1. **Create & activate virtual environment:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. **Configure environment variables:**
   ```powershell
   Copy-Item .env.example .env   # then fill in the values
   ```
   Required settings: `DATABASE_URL`, `JWT_SECRET`, `GEMINI_API_KEY`, `GEMINI_MODEL`.
   - Uses SQLite locally (`sqlite:///./twiggy.db`) or Neon Postgres in production (`postgresql://...?sslmode=require`).

3. **Seed database & run server:**
   ```powershell
   cd backend
   python seed.py
   uvicorn main:app --workers 1
   ```
   *(Run with `--workers 1` because the high-value `> ₹2,000` confirmation flag is stored in memory.)*

   Open [http://localhost:8000](http://localhost:8000).

## Test Token and MCP
```bash
curl -X POST [https://twiggy-genie-7gk8.onrender.com/api/eval/token](https://twiggy-genie-7gk8.onrender.com/api/eval/token) \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```
Connect MCP Inspector (or any Streamable HTTP client) to `https://twiggy-genie-7gk8.onrender.com/mcp` with header `Authorization: Bearer <token>`.

## Evals
```bash
python evals/run_evals.py
```

## Eval Results
40 sample intents, `gemini-3.5-flash-lite`, single-turn.

| Metric | First full run | Latest run |
|---|---|---|
| Task success | 82.5% (33/40) | 100% (40/40) |
| Constraint violations | 0 | 0 |
| Avg tool calls | 2.92 | 3.0 |
| Avg latency | 9.6 s | 10.7 s |
| Est. cost per run | not recorded | ~$0.12 |

First-run failures: three intents ran out of agent steps after repeated searches, and four hit API rate limits. Fix: searches are capped at two per message and the last step must reply in text. The first run also used a different model setting (`gemini-2.5-flash`).

Scoring is rule-based (diet, allergens, budget, no unconfirmed order, an answer was given, a question was asked where expected). It does not verify that every reply is factually correct. Multi-turn flows are tested by hand.

## Known Limits
- Reply text does not stream token by token.
- One cart holds items from one restaurant at a time.
- The high-value (`> ₹2,000`) confirmation flag is stored in memory, so run with a single worker (`--workers 1`).
- Multi-turn swaps, voice, profile editing, and group orders are tested by hand.
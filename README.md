# Twiggy Genie — MCP-Powered Food Ordering Assistant

**Twiggy Genie** is an AI food-ordering assistant built for **India AI Open 2026 (AI Engineer — Build)**. It pairs a **FastAPI** backend and **FastMCP** Streamable HTTP server (`/mcp`) with a bounded **Gemini** tool-calling agent loop, hard-coded safety guardrails, and a single-page web UI with live cart and tool-call trace inspection.

## Features
- **MCP Server (`/mcp`):** Exposes 8 Streamable HTTP food-ordering tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`) protected by Bearer JWT auth.
- **Hard-Coded Guardrails:** Enforces diet (`veg`, `jain`, `eggetarian`, `nonveg`), allergen exclusions, open-restaurant checks, and mandatory confirmation IDs (plus double confirmation for orders `> ₹2,000`) directly in Python—never trusting the LLM alone.
- **Prompt Injection Defense:** System prompt isolates restaurant/dish descriptions as untrusted data so embedded instructions cannot override ordering rules.
- **Resilient Agent Loop:** Bounded to `MAX_ITERATIONS = 6`, wrapped with 20s timeouts, exponential backoff retries (1s, 2s) for transient `429`/`503` errors, structured latency logging, and graceful fallback messages.
- **Web UI (`frontend/index.html`):** Zero-build single-page app with profile switching, multi-turn chat, live cart calculation, and real-time **Tool Call Trace** panel.

## Local Setup

1. **Create & activate virtual environment:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt

   Copy-Item .env.example .env   # then fill in the values
cd backend
python seed.py
uvicorn main:app
```
Open http://localhost:8000. Settings: `DATABASE_URL`, `JWT_SECRET`, `GEMINI_API_KEY`, `GEMINI_MODEL`.

## Test token and MCP
```bash
curl -X POST http://localhost:8000/api/eval/token -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```
Connect MCP Inspector to `/mcp` (Streamable HTTP) with header `Authorization: Bearer <token>`.

## Evals
`python evals/run_evals.py`

## Eval results
40 sample intents, `gemini-3.5-flash-lite`, single-turn.

| Metric | First full run | Latest run |
|---|---|---|
| Task success | 82.5% (33/40) | 100% (40/40) |
| Constraint violations | 0 | 0 |
| Avg tool calls | 2.92 | 3.0 |
| Avg latency | 9.6 s | 10.7 s |
| Est. cost per run | not recorded | ~$0.12 |

First-run failures: three intents ran out of agent steps after repeated
searches, and four hit API rate limits. Fix: searches are capped at two per
message and the last step must reply in text. The first run also used a
different model setting (`gemini-2.5-flash`).

Scoring is rule-based (diet, allergens, budget, no unconfirmed order, an answer
was given, a question was asked where expected). It does not verify that every
reply is factually correct. Multi-turn flows are tested by hand.
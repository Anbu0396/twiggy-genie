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
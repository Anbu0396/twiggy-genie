# Architecture

Web UI -> FastAPI `/api/chat` -> Genie (Gemini loop, max 6 steps) -> MCP tools -> services -> database.
External assistants reach the same tools at `/mcp` with a per-user Bearer token.

## Why the confirmation ID lives in code
A prompt can be ignored or injected. `preview_order` stores an ID tied to the user, a cart hash and a 10-minute expiry. `place_order` rejects missing, reused, expired or changed-cart IDs. Genie also requires the preview to come from an earlier turn and the user to say yes.

## Ask vs act
The system prompt tells Genie to act on lookups and clear edits, and ask one question when a request is ambiguous.

## Guardrails
Diet, allergen, closed-restaurant and high-value checks run in Python. Restaurant descriptions are not sent to the model.

## Limits
ETA uses the geocoded address, or the city centre if it cannot be located. The high-value second confirmation is held in memory, so run one worker.

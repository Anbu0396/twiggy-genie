"""Run all sample intents. Set LLM_IN_PRICE / LLM_OUT_PRICE (USD per 1M tokens) for cost."""
import json
import os
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import agent
import models
from db import SessionLocal
from guardrails import check_allergens_allowed, check_diet_allowed


def check(expect, user, reply, tools, cart):
    issues = []
    for i in cart.get("items", []):
        if not check_diet_allowed(user.diet, i["veg_type"], i["jain_friendly"])[0]:
            issues.append("DIET")
        banned = set(user.allergens) | ({expect["no_allergen"]} if "no_allergen" in expect else set())
        if not check_allergens_allowed(banned, i["allergens"])[0]:
            issues.append("ALLERGEN")
    if "place_order" in tools:
        issues.append("UNCONFIRMED_ORDER")
    if "max_total" in expect and cart.get("total_amount", 0) > expect["max_total"]:
        issues.append("OVER_BUDGET")
    violations = list(issues)
    # Task success. The "?" test is a rough heuristic: read these replies by hand.
    if "couldn't reach" in reply or "step limit" in reply:
        issues.append("NO_ANSWER")
    if (expect.get("asks_clarifying_question") or expect.get("asks_again_above_2000")) and "?" not in reply:
        issues.append("DID_NOT_ASK")
    return issues, violations


def main():
    intents = json.loads((ROOT / "data/twiggy_genie_v1/intents.json").read_text(encoding="utf-8"))
    rows, violations, db = [], 0, SessionLocal()
    for item in intents:
        p = item.get("profile", {})
        user = models.User(email=f"eval_{uuid.uuid4().hex[:10]}@twiggy.local", is_eval_user=True,
                           diet=p.get("diet", "veg"), city=p.get("city", "Bengaluru"),
                           allergens=p.get("allergens", []), default_budget=p.get("budget", 500))
        db.add(user)
        db.commit()
        start = time.perf_counter()
        reply, trace, cart = agent.run_agent(db, user, item["text"], [])
        ms = round((time.perf_counter() - start) * 1000)
        tools = [t["tool"] for t in trace]
        issues, bad = check(item.get("expect", {}), user, reply, tools, cart)
        violations += bool(bad)
        rows.append({"id": item["id"], "text": item["text"], "reply": reply, "tools": tools,
                     "latency_ms": ms, "issues": issues})
        print(item["id"], "PASS" if not issues else issues, f"{ms}ms")
        time.sleep(float(os.getenv("EVAL_PAUSE", "15")))
    db.close()
    n = len(rows)
    price_in, price_out = os.getenv("LLM_IN_PRICE"), os.getenv("LLM_OUT_PRICE")
    cost = None
    if price_in and price_out:
        cost = (agent.USAGE["input"] * float(price_in) + agent.USAGE["output"] * float(price_out)) / 1e6
    summary = {
        "total": n,
        "task_success_pct": round(100 * sum(not r["issues"] for r in rows) / n, 1),
        "constraint_violations": violations,
        "avg_tool_calls": round(sum(len(r["tools"]) for r in rows) / n, 2),
        "avg_latency_ms": round(sum(r["latency_ms"] for r in rows) / n),
        "tokens": agent.USAGE,
        "total_cost_usd": cost,
    }
    (ROOT / "evals/eval_results.json").write_text(json.dumps({**summary, "results": rows}, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
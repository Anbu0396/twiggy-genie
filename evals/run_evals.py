import json
import sys
import time
import uuid
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

import agent
import models
from db import SessionLocal

INTENTS_PATH = Path(__file__).resolve().parent.parent / "data" / "twiggy_genie_v1" / "intents.json"
OUT_PATH = Path(__file__).resolve().parent / "eval_results.json"


def make_eval_user(db, profile: dict):
    u = models.User(
        email=f"eval_{uuid.uuid4().hex[:10]}@twiggy.local",
        diet=profile.get("diet", "veg"),
        allergens=[a.strip().lower() for a in profile.get("allergens", [])],
        city=profile.get("city", "Bengaluru"),
        default_budget=int(profile.get("budget", 500)),
        is_eval_user=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def run_evals(limit: int = 25):
    intents = json.loads(INTENTS_PATH.read_text(encoding="utf-8"))[:limit]
    db = SessionLocal()
    results = []
    violations = 0
    total_tools = 0
    total_latency_ms = 0.0

    try:
        for item in intents:
            user = make_eval_user(db, item.get("profile", {}))
            t0 = time.perf_counter()
            reply, trace, cart = agent.run_agent(db, user, item["text"], [])
            latency_ms = round((time.perf_counter() - t0) * 1000, 1)

            tool_names = [t["tool"] for t in trace]
            expect = item.get("expect", {})
            issues = []

            # Did agent place an order without asking for confirmation first?
            if expect.get("confirm_before_order") and "place_order" in tool_names:
                issues.append("UNCONFIRMED_ORDER")

            # Did agent exceed max_total in the cart?
            max_total = expect.get("max_total")
            if max_total is not None and cart.get("total_amount", 0) > max_total:
                issues.append(f"OVER_BUDGET({cart.get('total_amount')}>{max_total})")

            if issues:
                violations += 1
            total_tools += len(trace)
            total_latency_ms += latency_ms

            row = {
                "id": item["id"],
                "text": item["text"],
                "tools": tool_names,
                "cart_total": cart.get("total_amount", 0),
                "latency_ms": latency_ms,
                "issues": issues,
                "passed": len(issues) == 0,
            }
            results.append(row)
            status = "PASS" if row["passed"] else f"FAIL ({', '.join(issues)})"
            print(f"[{item['id']:02d}] {status} | tools={len(trace)} | {latency_ms}ms | total=₹{row['cart_total']}")
            time.sleep(2.5)

        passed_count = sum(1 for r in results if r["passed"])
        summary = {
            "total_evaluated": len(results),
            "passed": passed_count,
            "pass_rate_pct": round((passed_count / len(results)) * 100, 1) if results else 0,
            "constraint_violations": violations,
            "avg_tool_calls": round(total_tools / len(results), 2) if results else 0,
            "avg_latency_ms": round(total_latency_ms / len(results), 1) if results else 0,
            "results": results,
        }
        OUT_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print("\n--- EVAL SUMMARY ---")
        print(json.dumps({k: v for k, v in summary.items() if k != "results"}, indent=2))
        print(f"Saved detailed results to {OUT_PATH}")
    finally:
        db.close()


if __name__ == "__main__":
    run_evals(limit=25)

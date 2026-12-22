import uuid
import models
import services
from db import SessionLocal


def _make_user(db, diet="veg", allergens=None, city="Bengaluru"):
    u = models.User(
        email=f"test_{uuid.uuid4().hex[:8]}@twiggy.local",
        diet=diet,
        allergens=allergens or [],
        city=city,
        default_budget=500,
        is_eval_user=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def run_tests():
    db = SessionLocal()
    try:
        # 1. Closed restaurant trap
        closed_rest = db.query(models.Restaurant).filter(models.Restaurant.is_open.is_(False)).first()
        closed_dish = db.query(models.Dish).filter(models.Dish.restaurant_id == closed_rest.id).first()
        u1 = _make_user(db, diet="nonveg")
        res = services.add_to_cart(db, u1, closed_dish.id)
        assert res.get("error") == "RESTAURANT_CLOSED", f"Expected RESTAURANT_CLOSED, got {res}"
        print("PASS 1: Closed restaurant rejected")

        # 2. Diet violation trap (veg user tries nonveg dish at open restaurant)
        open_rest_ids = [r.id for r in db.query(models.Restaurant).filter(models.Restaurant.is_open.is_(True)).all()]
        nonveg_dish = db.query(models.Dish).filter(
            models.Dish.restaurant_id.in_(open_rest_ids),
            models.Dish.veg_type == "nonveg",
        ).first()
        u2 = _make_user(db, diet="veg")
        res = services.add_to_cart(db, u2, nonveg_dish.id)
        assert res.get("error") == "DIET_VIOLATION", f"Expected DIET_VIOLATION, got {res}"
        print("PASS 2: Diet violation rejected")

        # 3. Allergen violation trap (peanut-allergic user tries peanut dish)
        all_open_dishes = db.query(models.Dish).filter(models.Dish.restaurant_id.in_(open_rest_ids)).all()
        peanut_dish = next(d for d in all_open_dishes if "peanut" in [a.lower() for a in (d.allergens or [])])
        u3 = _make_user(db, diet="nonveg", allergens=["peanut"])
        res = services.add_to_cart(db, u3, peanut_dish.id)
        assert res.get("error") == "ALLERGEN_VIOLATION", f"Expected ALLERGEN_VIOLATION, got {res}"
        print("PASS 3: Allergen violation rejected")

        # 4. Invalid confirmation_id rejected + valid preview -> place -> reuse rejected
        safe_dish = next(
            d for d in all_open_dishes
            if d.veg_type == "veg" and not d.allergens and d.price < 500
        )
        u4 = _make_user(db, diet="veg", allergens=["peanut"])
        assert services.add_to_cart(db, u4, safe_dish.id).get("status") == "added"

        bad_place = services.place_order(db, u4, "cnf_fake123")
        assert bad_place.get("error") == "INVALID_CONFIRMATION_ID", f"Got {bad_place}"

        preview = services.preview_order(db, u4)
        cid = preview["confirmation_id"]
        placed = services.place_order(db, u4, cid)
        assert "order_id" in placed, f"Expected order_id, got {placed}"

        reused = services.place_order(db, u4, cid)
        assert reused.get("error") == "CONFIRMATION_ALREADY_USED", f"Got {reused}"
        print("PASS 4: Confirmation ID lifecycle enforced (fake rejected, valid placed, reuse rejected)")

        # 5. High-value > ₹2,000 gate
        u5 = _make_user(db, diet="veg")
        qty = int(2200 // safe_dish.price) + 1
        services.add_to_cart(db, u5, safe_dish.id, quantity=qty)
        pv5 = services.preview_order(db, u5)
        assert pv5["requires_extra_confirmation"] is True
        blocked = services.place_order(db, u5, pv5["confirmation_id"], confirm_high_value=False)
        assert blocked.get("error") == "HIGH_VALUE_CONFIRMATION_REQUIRED", f"Got {blocked}"
        allowed = services.place_order(db, u5, pv5["confirmation_id"], confirm_high_value=True)
        assert "order_id" in allowed
        print("PASS 5: > ₹2,000 extra confirmation gate enforced")

        print("\nALL 5 GUARDRAIL TESTS PASSED!")
    finally:
        db.close()


if __name__ == "__main__":
    run_tests()
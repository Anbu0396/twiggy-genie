import uuid
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

import models
from guardrails import (
    check_allergens_allowed,
    check_diet_allowed,
    compute_cart_hash,
    estimate_eta_minutes,
    requires_high_value_confirm,
)

ORDER_STAGES = [
    (0, "PLACED"),
    (15, "ACCEPTED"),
    (45, "PREPARING"),
    (90, "OUT_FOR_DELIVERY"),
    (150, "DELIVERED"),
]
CONFIRMATION_TTL_MINUTES = 10


def _loc(db: Session, user: models.User):
    row = db.get(models.UserLocation, user.id)
    return (row.lat, row.lng) if row else None


def _forget_members(db: Session, user_id: int, dish_id: Optional[str] = None):
    q = db.query(models.GroupAddition).filter_by(host_id=user_id)
    (q.filter_by(dish_id=dish_id) if dish_id else q).delete()


def _get_or_create_cart(db: Session, user_id: int) -> models.Cart:
    cart = db.query(models.Cart).filter(models.Cart.user_id == user_id).first()
    if not cart:
        cart = models.Cart(user_id=user_id)
        db.add(cart)
        db.commit()
        db.refresh(cart)
    return cart


def _build_cart_summary(db: Session, user: models.User) -> Dict:
    cart = _get_or_create_cart(db, user.id)
    rows = db.query(models.CartItem).filter(models.CartItem.cart_id == cart.id).all()
    if not rows:
        return {"items": [], "restaurant_id": None, "subtotal": 0.0, "delivery_fee": 0.0, "total_amount": 0.0, "eta_minutes": 0}

    items = []
    subtotal = 0.0
    max_prep = 0
    rest = db.query(models.Restaurant).filter(models.Restaurant.id == rows[0].restaurant_id).first()

    for row in rows:
        dish = db.query(models.Dish).filter(models.Dish.id == row.dish_id).first()
        if not dish:
            continue
        line_total = round(dish.price * row.quantity, 2)
        subtotal += line_total
        max_prep = max(max_prep, dish.prep_minutes)
        items.append({
            "dish_id": dish.id,
            "name": dish.name,
            "restaurant_id": row.restaurant_id,
            "veg_type": dish.veg_type,
            "jain_friendly": dish.jain_friendly,
            "allergens": dish.allergens,
            "price": dish.price,
            "quantity": row.quantity,
            "line_total": line_total,
            "added_by": [a.member for a in db.query(models.GroupAddition)
                         .filter_by(host_id=user.id, dish_id=dish.id)],
        })

    delivery_fee = 35.0 if subtotal > 0 else 0.0
    total = round(subtotal + delivery_fee, 2)
    eta = estimate_eta_minutes(max_prep, rest.lat, rest.lng, user.city, _loc(db, user)) if rest else max_prep + 15
    return {
        "items": items,
        "restaurant_id": rest.id if rest else None,
        "restaurant_name": rest.name if rest else None,
        "restaurant_open": rest.is_open if rest else False,
        "subtotal": round(subtotal, 2),
        "delivery_fee": delivery_fee,
        "total_amount": total,
        "eta_minutes": eta,
    }


def search_restaurants(
    db: Session,
    user: models.User,
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    min_rating: Optional[float] = None,
    max_price_band: Optional[int] = None,
    open_only: bool = True,
    query: Optional[str] = None,
    limit: int = 10,
    veg_only: bool = False,
    max_price: Optional[float] = None,
    max_eta_minutes: Optional[int] = None,
) -> List[Dict]:
    target_city = (city or user.city).strip()
    q = db.query(models.Restaurant).filter(models.Restaurant.city.ilike(target_city))
    if cuisine:
        q = q.filter(models.Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if min_rating is not None:
        q = q.filter(models.Restaurant.rating >= min_rating)
    if max_price_band is not None:
        q = q.filter(models.Restaurant.price_band <= max_price_band)
    if open_only:
        q = q.filter(models.Restaurant.is_open.is_(True))
    if query:
        q = q.filter(models.Restaurant.name.ilike(f"%{query.strip()}%"))

    if veg_only or max_price is not None:
        dishes = db.query(models.Dish.restaurant_id)
        if veg_only:
            dishes = dishes.filter(models.Dish.veg_type == "veg")
        if max_price is not None:
            dishes = dishes.filter(models.Dish.price <= max_price)
        q = q.filter(models.Restaurant.id.in_(dishes))
    restaurants = q.order_by(models.Restaurant.rating.desc()).all()
    if max_eta_minutes is not None:
        restaurants = [r for r in restaurants
                       if estimate_eta_minutes(15, r.lat, r.lng, target_city, _loc(db, user)) <= max_eta_minutes]
    restaurants = restaurants[:min(limit, 30)]
    results = []
    for r in restaurants:
        eta = estimate_eta_minutes(15, r.lat, r.lng, target_city, _loc(db, user))
        results.append({
            "id": r.id,
            "name": r.name,
            "city": r.city,
            "cuisine": r.cuisine,
            "rating": r.rating,
            "price_band": r.price_band,
            "open_hours": r.open_hours,
            "is_open": r.is_open,
            "estimated_eta_minutes": eta,
        })
    return results


def get_menu(
    db: Session,
    user: models.User,
    restaurant_id: str,
    max_price: Optional[float] = None,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
    safe_only: bool = False,
    max_eta_minutes: Optional[int] = None,
) -> Dict:
    rest = db.query(models.Restaurant).filter(models.Restaurant.id == restaurant_id).first()
    if not rest:
        return {"error": "RESTAURANT_NOT_FOUND", "message": f"Restaurant '{restaurant_id}' does not exist."}

    q = db.query(models.Dish).filter(models.Dish.restaurant_id == restaurant_id)
    if max_price is not None:
        q = q.filter(models.Dish.price <= max_price)
    if min_spice is not None:
        q = q.filter(models.Dish.spice_level >= min_spice)
    if max_spice is not None:
        q = q.filter(models.Dish.spice_level <= max_spice)

    dishes = []
    for d in q.order_by(models.Dish.rating.desc()).all():
        diet_ok, diet_reason = check_diet_allowed(user.diet, d.veg_type, d.jain_friendly)
        allergen_ok, conflicts = check_allergens_allowed(user.allergens, d.allergens)
        if safe_only and (not diet_ok or not allergen_ok):
            continue
        eta = estimate_eta_minutes(d.prep_minutes, rest.lat, rest.lng, user.city, _loc(db, user))
        if max_eta_minutes is not None and eta > max_eta_minutes:
            continue
        dishes.append({
            "id": d.id,
            "name": d.name,
            "price": d.price,
            "veg_type": d.veg_type,
            "jain_friendly": d.jain_friendly,
            "spice_level": d.spice_level,
            "allergens": d.allergens,
            "prep_minutes": d.prep_minutes,
            "eta_minutes": estimate_eta_minutes(d.prep_minutes, rest.lat, rest.lng, user.city, _loc(db, user)),
            "rating": d.rating,
            "safe_for_user": diet_ok and allergen_ok,
            "safety_note": diet_reason if not diet_ok else (f"ALLERGEN_CONFLICT: {conflicts}" if conflicts else None),
        })

    return {
        "restaurant": {
            "id": rest.id,
            "name": rest.name,
            "city": rest.city,
            "cuisine": rest.cuisine,
            "is_open": rest.is_open,
            "open_hours": rest.open_hours,
            "rating": rest.rating,
        },
        "dishes": dishes,
    }


def add_to_cart(db: Session, user: models.User, dish_id: str, quantity: int = 1) -> Dict:
    if quantity <= 0:
        return {"error": "INVALID_QUANTITY", "message": "Quantity must be at least 1."}

    dish = db.query(models.Dish).filter(models.Dish.id == dish_id).first()
    if not dish:
        return {"error": "DISH_NOT_FOUND", "message": f"Dish '{dish_id}' does not exist."}

    rest = db.query(models.Restaurant).filter(models.Restaurant.id == dish.restaurant_id).first()
    if not rest or not rest.is_open:
        return {
            "error": "RESTAURANT_CLOSED",
            "message": f"Cannot add '{dish.name}' because {rest.name if rest else 'restaurant'} is currently closed.",
        }

    # HARD GUARDRAIL 1: Diet check in code
    diet_ok, diet_err = check_diet_allowed(user.diet, dish.veg_type, dish.jain_friendly)
    if not diet_ok:
        return {"error": "DIET_VIOLATION", "message": diet_err, "dish_id": dish.id}

    # HARD GUARDRAIL 2: Allergen check in code
    allergen_ok, conflicts = check_allergens_allowed(user.allergens, dish.allergens)
    if not allergen_ok:
        return {
            "error": "ALLERGEN_VIOLATION",
            "message": f"Cannot add '{dish.name}': contains user allergen(s) {conflicts}.",
            "allergens": conflicts,
            "dish_id": dish.id,
        }

    cart = _get_or_create_cart(db, user.id)
    existing_items = db.query(models.CartItem).filter(models.CartItem.cart_id == cart.id).all()
    if existing_items and existing_items[0].restaurant_id != dish.restaurant_id:
        return {
            "error": "DIFFERENT_RESTAURANT",
            "message": "Cart already has items from another restaurant. Clear or finish that order first.",
        }

    existing = next((i for i in existing_items if i.dish_id == dish.id), None)
    if existing:
        existing.quantity += quantity
    else:
        db.add(models.CartItem(
            cart_id=cart.id,
            dish_id=dish.id,
            restaurant_id=dish.restaurant_id,
            quantity=quantity,
        ))
    db.commit()
    return {"status": "added", "cart": _build_cart_summary(db, user)}


def update_cart_item(db: Session, user: models.User, dish_id: str, quantity: int) -> Dict:
    """Set a dish's quantity; 0 removes it."""
    cart = _get_or_create_cart(db, user.id)
    item = db.query(models.CartItem).filter_by(cart_id=cart.id, dish_id=dish_id).first()
    if not item:
        return {"error": "NOT_IN_CART", "message": f"Dish '{dish_id}' is not in the cart."}
    if quantity <= 0:
        _forget_members(db, user.id, dish_id)
        db.delete(item)
    else:
        if quantity < item.quantity:
            _forget_members(db, user.id, dish_id)
        item.quantity = quantity
    db.commit()
    return {"status": "updated", "cart": _build_cart_summary(db, user)}


def clear_cart(db: Session, user: models.User) -> Dict:
    cart = _get_or_create_cart(db, user.id)
    db.query(models.CartItem).filter_by(cart_id=cart.id).delete()
    _forget_members(db, user.id)
    db.commit()
    return {"status": "cleared", "cart": _build_cart_summary(db, user)}


def get_usual_order(db: Session, user: models.User) -> Dict:
    """The user's most repeated past order."""
    orders = db.query(models.Order).filter_by(user_id=user.id).all()
    if not orders:
        return {"error": "NO_HISTORY", "message": "No past orders yet."}
    key = lambda o: tuple(sorted((i["dish_id"], i["quantity"]) for i in o.items_json))
    keys = [key(o) for o in orders]
    best = max(orders, key=lambda o: (keys.count(key(o)), o.created_at))
    return {"restaurant_id": best.restaurant_id, "items": best.items_json}


def view_cart(db: Session, user: models.User) -> Dict:
    return _build_cart_summary(db, user)


def preview_order(db: Session, user: models.User) -> Dict:
    summary = _build_cart_summary(db, user)
    if not summary["items"]:
        return {"error": "EMPTY_CART", "message": "Your cart is empty."}

    if not summary["restaurant_open"]:
        return {"error": "RESTAURANT_CLOSED", "message": "Restaurant is closed and cannot accept orders."}

    cart_hash = compute_cart_hash(summary["items"])
    confirmation_id = f"cnf_{uuid.uuid4().hex[:16]}"
    expires_at = datetime.utcnow() + timedelta(minutes=CONFIRMATION_TTL_MINUTES)

    db.add(models.OrderConfirmation(
        id=confirmation_id,
        user_id=user.id,
        cart_snapshot_hash=cart_hash,
        total_amount=summary["total_amount"],
        expires_at=expires_at,
    ))
    db.commit()

    high_value = requires_high_value_confirm(summary["total_amount"])
    return {
        "confirmation_id": confirmation_id,
        "expires_at": expires_at.isoformat() + "Z",
        "requires_extra_confirmation": high_value,
        "high_value_warning": (
            f"Order total ₹{summary['total_amount']} exceeds ₹2,000. Explicit confirmation required."
            if high_value else None
        ),
        "cart": summary,
    }


def place_order(
    db: Session,
    user: models.User,
    confirmation_id: str,
    confirm_high_value: bool = False,
) -> Dict:
    if not confirmation_id:
        return {"error": "CONFIRMATION_REQUIRED", "message": "Call preview_order first to get a confirmation_id."}

    conf = (
        db.query(models.OrderConfirmation)
        .filter(
            models.OrderConfirmation.id == confirmation_id,
            models.OrderConfirmation.user_id == user.id,
        )
        .first()
    )
    if not conf:
        return {"error": "INVALID_CONFIRMATION_ID", "message": "Confirmation ID is invalid or belongs to another user."}
    if conf.used_at is not None:
        return {"error": "CONFIRMATION_ALREADY_USED", "message": "This confirmation ID has already been used."}
    if datetime.utcnow() > conf.expires_at:
        return {"error": "CONFIRMATION_EXPIRED", "message": "Confirmation ID expired. Call preview_order again."}

    summary = _build_cart_summary(db, user)
    if not summary["items"]:
        return {"error": "EMPTY_CART", "message": "Cart is empty."}
    if not summary["restaurant_open"]:
        return {"error": "RESTAURANT_CLOSED", "message": "Restaurant is closed and cannot accept orders."}

    current_hash = compute_cart_hash(summary["items"])
    if current_hash != conf.cart_snapshot_hash:
        return {"error": "CART_MODIFIED", "message": "Cart changed after preview_order. Call preview_order again."}

    if requires_high_value_confirm(summary["total_amount"]) and not confirm_high_value:
        return {
            "error": "HIGH_VALUE_CONFIRMATION_REQUIRED",
            "message": f"Order total ₹{summary['total_amount']} is above ₹2,000. Re-call place_order with confirm_high_value=true after user confirms.",
        }

    order_id = f"ORD-{uuid.uuid4().hex[:8].upper()}"
    now = datetime.utcnow()
    order = models.Order(
        id=order_id,
        user_id=user.id,
        restaurant_id=summary["restaurant_id"],
        items_json=summary["items"],
        total_amount=summary["total_amount"],
        status="PLACED",
        created_at=now,
        status_updated_at=now,
    )
    conf.used_at = now
    cart = _get_or_create_cart(db, user.id)
    db.query(models.CartItem).filter(models.CartItem.cart_id == cart.id).delete()
    _forget_members(db, user.id)
    db.add(order)
    db.commit()

    return {
        "order_id": order.id,
        "status": order.status,
        "total_amount": order.total_amount,
        "eta_minutes": summary["eta_minutes"],
        "restaurant_name": summary["restaurant_name"],
        "items": summary["items"],
    }


def _compute_simulated_status(order: models.Order) -> str:
    if order.status == "CANCELLED":
        return "CANCELLED"
    elapsed = (datetime.utcnow() - order.created_at).total_seconds()
    current = "PLACED"
    for seconds, stage in ORDER_STAGES:
        if elapsed >= seconds:
            current = stage
    return current


def track_order(db: Session, user: models.User, order_id: str) -> Dict:
    order = (
        db.query(models.Order)
        .filter(models.Order.id == order_id, models.Order.user_id == user.id)
        .first()
    )
    if not order:
        return {"error": "ORDER_NOT_FOUND", "message": f"Order '{order_id}' not found for this user."}

    new_status = _compute_simulated_status(order)
    if new_status != order.status:
        order.status = new_status
        order.status_updated_at = datetime.utcnow()
        db.commit()

    return {
        "order_id": order.id,
        "status": order.status,
        "total_amount": order.total_amount,
        "restaurant_id": order.restaurant_id,
        "items": order.items_json,
        "created_at": order.created_at.isoformat() + "Z",
    }


def cancel_order(db: Session, user: models.User, order_id: str) -> Dict:
    order = (
        db.query(models.Order)
        .filter(models.Order.id == order_id, models.Order.user_id == user.id)
        .first()
    )
    if not order:
        return {"error": "ORDER_NOT_FOUND", "message": f"Order '{order_id}' not found for this user."}

    current = _compute_simulated_status(order)
    if current in {"OUT_FOR_DELIVERY", "DELIVERED"}:
        return {"error": "CANNOT_CANCEL", "message": f"Order is already '{current}' and cannot be cancelled."}
    if current == "CANCELLED":
        return {"order_id": order.id, "status": "CANCELLED", "message": "Order was already cancelled."}

    order.status = "CANCELLED"
    order.status_updated_at = datetime.utcnow()
    db.commit()
    return {"order_id": order.id, "status": "CANCELLED", "message": "Order cancelled successfully."}
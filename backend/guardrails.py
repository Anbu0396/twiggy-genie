import hashlib
import json
import math
import re
from typing import Iterable, List, Optional, Tuple

# Approximate city centers for ETA distance calculation when user has no exact lat/lng
CITY_CENTERS = {
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}

HIGH_VALUE_THRESHOLD = 2000.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def estimate_eta_minutes(
    prep_minutes: int,
    rest_lat: float,
    rest_lng: float,
    city: str,
    location: Optional[Tuple[float, float]] = None,
) -> int:
    user_lat, user_lng = CITY_CENTERS.get(city.strip().lower(), (rest_lat, rest_lng))
    if location and haversine_km(*location, user_lat, user_lng) <= 50:  # same city
        user_lat, user_lng = location
    dist_km = haversine_km(rest_lat, rest_lng, user_lat, user_lng)
    # Assume ~20 km/h urban delivery speed (~3 min/km) + 5 min pickup buffer, capped reasonably
    travel_min = min(40, max(5, round(dist_km * 3) + 5))
    return int(prep_minutes) + travel_min


def check_diet_allowed(user_diet: str, dish_veg_type: str, jain_friendly: bool) -> Tuple[bool, Optional[str]]:
    u_diet = user_diet.strip().lower()
    d_type = dish_veg_type.strip().lower()

    if u_diet == "jain":
        if d_type == "veg" and jain_friendly:
            return True, None
        return False, f"DIET_VIOLATION: user diet is 'jain', dish is veg_type='{d_type}', jain_friendly={jain_friendly}"

    if u_diet == "veg":
        if d_type == "veg":
            return True, None
        return False, f"DIET_VIOLATION: user diet is 'veg', dish is veg_type='{d_type}'"

    if u_diet == "eggetarian":
        if d_type in {"veg", "egg"}:
            return True, None
        return False, f"DIET_VIOLATION: user diet is 'eggetarian', dish is veg_type='{d_type}'"

    return True, None


def check_allergens_allowed(user_allergens: Iterable[str], dish_allergens: Iterable[str]) -> Tuple[bool, List[str]]:
    u_set = {a.strip().lower() for a in (user_allergens or []) if a}
    d_set = {a.strip().lower() for a in (dish_allergens or []) if a}
    overlap = sorted(u_set.intersection(d_set))
    return (len(overlap) == 0), overlap


ALLERGEN_WORDS = {
    "peanut": "peanuts?|nuts", "tree_nut": "tree ?nuts?|nuts|cashews?|almonds?",
    "dairy": "dairy|milk|lactose", "gluten": "gluten|wheat", "egg": "eggs?",
    "soy": "soya?", "shellfish": "shellfish|prawns?|shrimps?",
}


def allergens_in_text(text: str) -> set:
    """Allergens the user rules out in chat, e.g. 'no peanuts' or 'dairy free'."""
    found = set()
    for name, words in ALLERGEN_WORDS.items():
        pat = rf"\b(?:no|without|avoid|allergic to|allergy to|can'?t (?:eat|have)|cannot (?:eat|have))\s+(?:any\s+)?(?:{words})\b|\b(?:{words})[ -](?:free|allergy)\b"
        if re.search(pat, text.lower()):
            found.add(name)
    return found


def compute_cart_hash(items: List[dict]) -> str:
    # Canonical sort ensures identical carts always produce the same hash
    canonical = sorted(
        [{"dish_id": i["dish_id"], "quantity": i["quantity"], "price": i["price"]} for i in items],
        key=lambda x: x["dish_id"],
    )
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def requires_high_value_confirm(total_amount: float) -> bool:
    return total_amount > HIGH_VALUE_THRESHOLD
import json
from pathlib import Path

from db import Base, SessionLocal, engine
import models

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "twiggy_genie_v1"


def seed():
    # Create tables if they don't exist yet
    Base.metadata.create_all(bind=engine)

    restaurants_data = json.loads((DATA_DIR / "restaurants.json").read_text(encoding="utf-8"))
    dishes_data = json.loads((DATA_DIR / "dishes.json").read_text(encoding="utf-8"))

    db = SessionLocal()
    try:
        for r in restaurants_data:
            db.merge(
                models.Restaurant(
                    id=r["id"],
                    name=r["name"],
                    city=r["city"],
                    cuisine=r["cuisine"],
                    description=r.get("description", ""),
                    lat=float(r["lat"]),
                    lng=float(r["lng"]),
                    rating=float(r.get("rating", 4.0)),
                    open_hours=r.get("open_hours", ""),
                    is_open=bool(r.get("is_open", True)),
                    price_band=int(r.get("price_band", 2)),
                )
            )
        db.commit()

        for d in dishes_data:
            db.merge(
                models.Dish(
                    id=d["id"],
                    restaurant_id=d["restaurant_id"],
                    name=d["name"],
                    veg_type=d["veg_type"].strip().lower(),
                    jain_friendly=bool(d.get("jain_friendly", False)),
                    spice_level=int(d.get("spice_level", 1)),
                    allergens=[a.strip().lower() for a in d.get("allergens", [])],
                    price=float(d["price"]),
                    prep_minutes=int(d.get("prep_minutes", 15)),
                    rating=float(d.get("rating", 4.0)),
                )
            )
        db.commit()

        r_count = db.query(models.Restaurant).count()
        d_count = db.query(models.Dish).count()
        open_count = db.query(models.Restaurant).filter(models.Restaurant.is_open.is_(True)).count()
        print(f"Seed complete -> restaurants: {r_count} (open: {open_count}, closed: {r_count - open_count}), dishes: {d_count}")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
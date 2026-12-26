from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Float, Boolean, Text, DateTime, ForeignKey, JSON
)
from db import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=True)
    password_hash = Column(String, nullable=True)
    diet = Column(String, nullable=False, default="veg")  # veg | jain | eggetarian | nonveg
    allergens = Column(JSON, nullable=False, default=list)
    city = Column(String, nullable=False, default="Bengaluru")
    address = Column(String, nullable=True)
    default_budget = Column(Integer, nullable=False, default=500)
    is_eval_user = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class Restaurant(Base):
    __tablename__ = "restaurants"

    id = Column(String, primary_key=True, index=True)  # R001 to R120
    name = Column(String, nullable=False)
    city = Column(String, index=True, nullable=False)
    cuisine = Column(String, index=True, nullable=False)
    description = Column(Text, nullable=True)  # UNTRUSTED data (may contain prompt injections)
    lat = Column(Float, nullable=False)
    lng = Column(Float, nullable=False)
    rating = Column(Float, nullable=False, default=4.0)
    open_hours = Column(String, nullable=True)
    is_open = Column(Boolean, nullable=False, default=True)
    price_band = Column(Integer, nullable=False, default=2)


class Dish(Base):
    __tablename__ = "dishes"

    id = Column(String, primary_key=True, index=True)  # D0001 to D3000
    restaurant_id = Column(String, ForeignKey("restaurants.id"), index=True, nullable=False)
    name = Column(String, nullable=False)
    veg_type = Column(String, index=True, nullable=False)  # veg | egg | nonveg
    jain_friendly = Column(Boolean, index=True, nullable=False, default=False)
    spice_level = Column(Integer, index=True, nullable=False, default=2)  # 1 to 5
    allergens = Column(JSON, nullable=False, default=list)
    price = Column(Float, nullable=False)
    prep_minutes = Column(Integer, nullable=False, default=15)
    rating = Column(Float, nullable=False, default=4.0)


class Cart(Base):
    __tablename__ = "carts"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class CartItem(Base):
    __tablename__ = "cart_items"

    id = Column(Integer, primary_key=True, index=True)
    cart_id = Column(Integer, ForeignKey("carts.id"), index=True, nullable=False)
    dish_id = Column(String, ForeignKey("dishes.id"), nullable=False)
    restaurant_id = Column(String, ForeignKey("restaurants.id"), nullable=False)
    quantity = Column(Integer, nullable=False, default=1)


class OrderConfirmation(Base):
    __tablename__ = "order_confirmations"

    id = Column(String, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    cart_snapshot_hash = Column(String, nullable=False)
    total_amount = Column(Float, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)


class Order(Base):
    __tablename__ = "orders"

    id = Column(String, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    restaurant_id = Column(String, ForeignKey("restaurants.id"), nullable=False)
    items_json = Column(JSON, nullable=False)
    total_amount = Column(Float, nullable=False)
    status = Column(String, nullable=False, default="PLACED")
    created_at = Column(DateTime, default=datetime.utcnow)
    status_updated_at = Column(DateTime, default=datetime.utcnow)

class UserLocation(Base):
    __tablename__ = "user_locations"

    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    lat = Column(Float, nullable=False)
    lng = Column(Float, nullable=False)


class GroupAddition(Base):
    __tablename__ = "group_additions"

    id = Column(Integer, primary_key=True)
    host_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    dish_id = Column(String, nullable=False)
    member = Column(String, nullable=False)

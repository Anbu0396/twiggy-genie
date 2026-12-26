"""Typed MCP outputs. Error results use the error/message fields."""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict


class Result(BaseModel):
    model_config = ConfigDict(extra="allow")
    error: Optional[str] = None
    message: Optional[str] = None


class Item(BaseModel):
    model_config = ConfigDict(extra="allow")
    dish_id: str
    name: str
    quantity: int
    price: float


class Cart(Result):
    items: Optional[List[Item]] = None
    total_amount: Optional[float] = None
    eta_minutes: Optional[int] = None


class CartChange(Result):
    status: Optional[str] = None
    cart: Optional[Cart] = None


class Menu(Result):
    restaurant: Optional[Dict[str, Any]] = None
    dishes: Optional[List[Dict[str, Any]]] = None


class Preview(Result):
    confirmation_id: Optional[str] = None
    requires_extra_confirmation: Optional[bool] = None
    cart: Optional[Cart] = None


class Order(Result):
    order_id: Optional[str] = None
    status: Optional[str] = None
    total_amount: Optional[float] = None
    items: Optional[List[Item]] = None

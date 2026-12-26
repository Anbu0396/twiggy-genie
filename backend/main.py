import contextlib
import hashlib
import hmac
import json
import os
import queue
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Literal

import httpx
import jwt
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

import agent
import models
import services
from guardrails import check_allergens_allowed, check_diet_allowed
from db import Base, SessionLocal, engine, get_db
from mcp_server import current_user_id, mcp

JWT_SECRET = os.environ["JWT_SECRET"]  # no public fallback
FRONTEND = Path(__file__).resolve().parent.parent / "frontend" / "index.html"
Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
mcp_app = mcp.streamable_http_app()


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Genie API", lifespan=lifespan)


class Profile(BaseModel):
    diet: Diet = "veg"
    allergens: List[str] = Field(default_factory=list)
    city: str = "Bengaluru"


class EvalTokenRequest(Profile):
    budget: int = Field(500, gt=0)


class Login(BaseModel):
    email: str
    password: str


class Signup(Profile, Login):
    address: str = ""
    default_budget: int = Field(500, gt=0)


class ChatRequest(BaseModel):
    message: str = Field(max_length=1000)
    history: List[dict] = Field(default_factory=list)


def _clean(items: List[str]) -> List[str]:
    return [a.strip().lower() for a in items if a.strip()]


def _hash(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def _token(user_id: int) -> str:
    exp = datetime.now(timezone.utc) + timedelta(hours=24)
    return jwt.encode({"sub": str(user_id), "exp": exp}, JWT_SECRET, algorithm="HS256")


def _user_id(token: str) -> int:
    try:
        return int(jwt.decode(token, JWT_SECRET, algorithms=["HS256"])["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(401, "Invalid or expired token")


def current_user(c: HTTPAuthorizationCredentials = Depends(HTTPBearer()), db: Session = Depends(get_db)):
    user = db.get(models.User, _user_id(c.credentials))
    if not user:
        raise HTTPException(401, "User not found")
    return user


def _save(db: Session, **fields) -> models.User:
    user = models.User(**fields)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@app.middleware("http")
async def mcp_auth(request: Request, call_next):
    if not request.url.path.startswith("/mcp"):
        return await call_next(request)
    auth = request.headers.get("Authorization", "")
    try:
        uid = _user_id(auth.removeprefix("Bearer ").strip())
        with SessionLocal() as db:
            if not db.get(models.User, uid):
                raise HTTPException(401, "User not found")
    except HTTPException as exc:
        return JSONResponse({"error": "UNAUTHORIZED", "message": exc.detail}, status_code=401)
    ctx = current_user_id.set(uid)
    try:
        return await call_next(request)
    finally:
        current_user_id.reset(ctx)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/")
def home():
    return FileResponse(FRONTEND)


@app.post("/api/eval/token")
def eval_token(p: EvalTokenRequest, db: Session = Depends(get_db)):
    user = _save(db, email=f"eval_{uuid.uuid4().hex[:12]}@twiggy.local", diet=p.diet,
                 allergens=_clean(p.allergens), city=p.city.strip(),
                 default_budget=p.budget, is_eval_user=True)
    return {"token": _token(user.id)}


@app.post("/api/auth/signup")
def signup(req: Signup, db: Session = Depends(get_db)):
    email = req.email.strip().lower()
    if not email or len(req.password) < 8:
        raise HTTPException(400, "Enter an email and a password of 8+ characters")
    if db.query(models.User).filter_by(email=email).first():
        raise HTTPException(400, "Email already registered")
    salt = secrets.token_hex(16)
    user = _save(db, email=email, password_hash=f"{salt}${_hash(req.password, salt)}",
                 diet=req.diet, allergens=_clean(req.allergens), city=req.city.strip(),
                 address=req.address.strip(), default_budget=req.default_budget)
    _locate(db, user)
    return {"token": _token(user.id)}


@app.post("/api/auth/login")
def login(req: Login, db: Session = Depends(get_db)):
    user = db.query(models.User).filter_by(email=req.email.strip().lower()).first()
    salt, _, digest = ((user.password_hash if user else "") or "").partition("$")
    if not digest or not hmac.compare_digest(_hash(req.password, salt), digest):
        raise HTTPException(401, "Invalid email or password")
    return {"token": _token(user.id)}


def _locate(db: Session, user: models.User):
    """Geocode the address (OpenStreetMap). ETA falls back to the city centre."""
    db.query(models.UserLocation).filter_by(user_id=user.id).delete()
    if user.address:
        try:
            hit = httpx.get("https://nominatim.openstreetmap.org/search", timeout=4,
                            params={"q": f"{user.address}, {user.city}, India", "format": "json", "limit": 1},
                            headers={"User-Agent": "twiggy-genie-demo"}).json()[0]
            db.add(models.UserLocation(user_id=user.id, lat=float(hit["lat"]), lng=float(hit["lon"])))
        except Exception:
            agent.logger.info("address_not_located user=%s", user.id)
    db.commit()


class ProfileUpdate(Profile):
    address: str = ""
    default_budget: int = Field(500, gt=0)


@app.get("/api/profile")
def get_profile(user=Depends(current_user), db: Session = Depends(get_db)):
    return {"address": user.address or "", "city": user.city, "diet": user.diet,
            "allergens": user.allergens, "default_budget": user.default_budget,
            "address_located": db.get(models.UserLocation, user.id) is not None}


@app.put("/api/profile")
def put_profile(p: ProfileUpdate, user=Depends(current_user), db: Session = Depends(get_db)):
    user.diet, user.city, user.address = p.diet, p.city.strip(), p.address.strip()
    user.allergens, user.default_budget = _clean(p.allergens), p.default_budget
    db.commit()
    services.clear_cart(db, user)  # old items may break the new diet or allergens
    _locate(db, user)
    return get_profile(user, db)


@app.get("/api/cart")
def cart(user=Depends(current_user), db: Session = Depends(get_db)):
    return services.view_cart(db, user)


@app.post("/api/chat")
def chat(req: ChatRequest, user=Depends(current_user), db: Session = Depends(get_db)):
    reply, trace, snapshot = agent.run_agent(db, user, req.message, req.history)
    return {"reply": reply, "tool_trace": trace, "cart": snapshot}


def _sse(data) -> str:
    return f"data: {json.dumps(data, default=str)}\n\n"


@app.post("/api/chat/stream")
def chat_stream(req: ChatRequest, user=Depends(current_user)):
    """Tool calls are pushed as they happen, then the reply."""
    uid, events = user.id, queue.Queue()

    def work():
        try:
            with SessionLocal() as db:
                reply, _, cart = agent.run_agent(db, db.get(models.User, uid), req.message, req.history,
                                                 on_event=lambda t: events.put({"tool": t}))
            events.put({"reply": reply, "cart": cart})
        except Exception:
            agent.logger.exception("chat_failed")
            events.put({"reply": "Something went wrong. Check your cart and orders before retrying."})
        events.put(None)

    threading.Thread(target=work, daemon=True).start()
    return StreamingResponse((_sse(e) for e in iter(events.get, None)), media_type="text/event-stream")


@app.get("/api/orders/stream")
def order_stream(user=Depends(current_user)):
    """Order history, re-sent every 5s while any order is still moving."""
    uid = user.id

    def feed():
        for _ in range(60):
            with SessionLocal() as db:
                u = db.get(models.User, uid)
                ids = [o.id for o in db.query(models.Order).filter_by(user_id=uid)
                       .order_by(models.Order.created_at.desc()).limit(10)]
                orders = [services.track_order(db, u, i) for i in ids]
            yield _sse(orders)
            if all(o["status"] in ("DELIVERED", "CANCELLED") for o in orders):
                return
            time.sleep(5)

    return StreamingResponse(feed(), media_type="text/event-stream")


# ---- Group orders: friends add to the host's cart; only the host can order ----
class GroupAdd(Profile):
    dish_id: str
    name: str = Field("Friend", max_length=30)


def _host(token: str, db: Session) -> models.User:
    try:
        host = db.get(models.User, jwt.decode(token, JWT_SECRET, algorithms=["HS256"])["grp"])
    except (jwt.PyJWTError, KeyError):
        host = None
    if not host:
        raise HTTPException(401, "This invite link is invalid or expired")
    return host


@app.post("/api/group/link")
def group_link(user=Depends(current_user)):
    exp = datetime.now(timezone.utc) + timedelta(hours=2)
    return {"token": jwt.encode({"grp": user.id, "exp": exp}, JWT_SECRET, algorithm="HS256")}


@app.get("/api/group/{token}")
def group_menu(token: str, db: Session = Depends(get_db)):
    host = _host(token, db)
    cart = services.view_cart(db, host)
    if not cart["restaurant_id"]:
        return {"dishes": []}
    return services.get_menu(db, host, cart["restaurant_id"], safe_only=True)


@app.post("/api/group/{token}/add")
def group_add(token: str, req: GroupAdd, db: Session = Depends(get_db)):
    host = _host(token, db)
    dish = db.get(models.Dish, req.dish_id)
    if not dish or dish.restaurant_id != services.view_cart(db, host)["restaurant_id"]:
        raise HTTPException(400, "Pick a dish from this restaurant")
    if not check_diet_allowed(req.diet, dish.veg_type, dish.jain_friendly)[0]:
        raise HTTPException(400, "That dish does not fit your diet")
    if not check_allergens_allowed(_clean(req.allergens), dish.allergens)[0]:
        raise HTTPException(400, "That dish has one of your allergens")
    result = services.add_to_cart(db, host, dish.id)  # host's rules apply too
    if "error" in result:
        raise HTTPException(400, result["message"])
    db.add(models.GroupAddition(host_id=host.id, dish_id=dish.id, member=req.name.strip() or "Friend"))
    db.commit()
    return {"status": "added"}


app.mount("/", mcp_app)  # keep last: serves /mcp

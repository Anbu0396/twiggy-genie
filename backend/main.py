import contextlib
import hashlib
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Literal

import jwt
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

import agent
import models
import services
from db import Base, SessionLocal, engine, get_db
from mcp_server import current_user_id, mcp

Base.metadata.create_all(bind=engine)

JWT_SECRET = os.getenv("JWT_SECRET", "twiggy-dev-secret-change-me")
JWT_ALGORITHM = "HS256"
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    async with contextlib.AsyncExitStack() as stack:
        await stack.enter_async_context(mcp.session_manager.run())
        yield


app = FastAPI(title="Twiggy Genie API", lifespan=lifespan)
bearer_scheme = HTTPBearer()


class EvalTokenRequest(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: List[str] = Field(default_factory=list)
    city: str
    budget: int = Field(gt=0)


class EvalTokenResponse(BaseModel):
    token: str


class SignupRequest(BaseModel):
    email: str
    password: str
    diet: Literal["veg", "jain", "eggetarian", "nonveg"] = "veg"
    allergens: List[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    address: str = ""
    default_budget: int = 500


class LoginRequest(BaseModel):
    email: str
    password: str


class ChatRequest(BaseModel):
    message: str
    history: List[dict] = Field(default_factory=list)


def _hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def create_access_token(user_id: int) -> str:
    payload = {
        "sub": str(user_id),
        "exp": datetime.now(timezone.utc) + timedelta(hours=24),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def _decode_user_id(token: str) -> int:
    payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    return int(payload["sub"])


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> models.User:
    try:
        user_id = _decode_user_id(credentials.credentials)
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired bearer token",
        )
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )
    return user


@app.middleware("http")
async def mcp_bearer_auth(request: Request, call_next):
    if request.url.path.startswith("/mcp"):
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return JSONResponse(
                status_code=401,
                content={"error": "UNAUTHORIZED", "message": "Missing Bearer token for /mcp"},
            )
        token = auth.split(" ", 1)[1].strip()
        try:
            uid = _decode_user_id(token)
        except (jwt.PyJWTError, KeyError, ValueError):
            return JSONResponse(
                status_code=401,
                content={"error": "INVALID_TOKEN", "message": "Invalid or expired Bearer token"},
            )
        db = SessionLocal()
        try:
            exists = db.query(models.User.id).filter(models.User.id == uid).first()
        finally:
            db.close()
        if not exists:
            return JSONResponse(
                status_code=401,
                content={"error": "USER_NOT_FOUND", "message": "Token user does not exist"},
            )
        ctx_token = current_user_id.set(uid)
        try:
            return await call_next(request)
        finally:
            current_user_id.reset(ctx_token)
    return await call_next(request)


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.post("/api/eval/token", response_model=EvalTokenResponse)
def create_eval_token(profile: EvalTokenRequest, db: Session = Depends(get_db)):
    eval_user = models.User(
        email=f"eval_{uuid.uuid4().hex[:12]}@twiggy.local",
        diet=profile.diet,
        allergens=[a.strip().lower() for a in profile.allergens],
        city=profile.city.strip(),
        default_budget=profile.budget,
        is_eval_user=True,
    )
    db.add(eval_user)
    db.commit()
    db.refresh(eval_user)
    return {"token": create_access_token(eval_user.id)}


@app.post("/api/auth/signup")
def signup(req: SignupRequest, db: Session = Depends(get_db)):
    existing = db.query(models.User).filter(models.User.email == req.email.strip().lower()).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")
    user = models.User(
        email=req.email.strip().lower(),
        password_hash=_hash_password(req.password),
        diet=req.diet,
        allergens=[a.strip().lower() for a in req.allergens],
        city=req.city.strip(),
        address=req.address.strip(),
        default_budget=req.default_budget,
        is_eval_user=False,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return {
        "token": create_access_token(user.id),
        "user": {
            "email": user.email,
            "diet": user.diet,
            "allergens": user.allergens,
            "city": user.city,
            "budget": user.default_budget,
        },
    }


@app.post("/api/auth/login")
def login(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email == req.email.strip().lower()).first()
    if not user or user.password_hash != _hash_password(req.password):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return {
        "token": create_access_token(user.id),
        "user": {
            "email": user.email,
            "diet": user.diet,
            "allergens": user.allergens,
            "city": user.city,
            "budget": user.default_budget,
        },
    }


@app.get("/api/me")
def get_me(user: models.User = Depends(get_current_user)):
    return {
        "email": user.email,
        "diet": user.diet,
        "allergens": user.allergens,
        "city": user.city,
        "default_budget": user.default_budget,
    }


@app.get("/api/cart")
def get_cart(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    return services.view_cart(db, user)


@app.post("/api/chat")
def chat(req: ChatRequest, user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    reply, tool_trace, cart = agent.run_agent(db, user, req.message, req.history)
    return {"reply": reply, "tool_trace": tool_trace, "cart": cart}


@app.get("/")
def serve_ui():
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return {"status": "ok", "message": "Twiggy Genie API running."}


# Mount FastMCP at "/" so its internal "/mcp" route is served at exactly /mcp
app.mount("/", mcp.streamable_http_app())

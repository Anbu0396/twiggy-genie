import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Literal

import jwt
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

import models
from db import Base, engine, get_db

# Create tables on startup
Base.metadata.create_all(bind=engine)

JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me")
JWT_ALGORITHM = "HS256"

app = FastAPI(title="Twiggy Genie API")
bearer_scheme = HTTPBearer()


class EvalTokenRequest(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: List[str] = Field(default_factory=list)
    city: str
    budget: int = Field(gt=0)


class EvalTokenResponse(BaseModel):
    token: str


def create_access_token(user_id: int) -> str:
    payload = {
        "sub": str(user_id),
        "exp": datetime.now(timezone.utc) + timedelta(hours=24),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> models.User:
    try:
        payload = jwt.decode(
            credentials.credentials, JWT_SECRET, algorithms=[JWT_ALGORITHM]
        )
        user_id = int(payload["sub"])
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

    token = create_access_token(eval_user.id)
    return {"token": token}
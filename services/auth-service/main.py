import os
import time
from typing import Optional

import jwt
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel

APP_NAME = "auth-service"
JWT_SECRET = os.getenv("JWT_SECRET", "tradops-dev-secret-change-in-prod")
JWT_ALGORITHM = "HS256"

app = FastAPI(title="TradOps Auth Service", version="1.0.0")

REQUEST_COUNT = Counter(
    "http_requests_total",
    "Total HTTP requests",
    ["service", "method", "path", "status"],
)
REQUEST_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["service", "path"],
)
LOGINS_TOTAL = Counter(
    "tradops_logins_total",
    "Total login attempts",
    ["outcome"],
)

USERS = {
    "ishunadarishika54@gmail.com": {
        "user_id": "TD1001",
        "name": "Ishu Nadar",
        "password": "tradops123",
    },
    "demo@tradops.in": {
        "user_id": "TD1002",
        "name": "TradOps Demo",
        "password": "demo123",
    },
}


class LoginRequest(BaseModel):
    email: str
    password: str


@app.middleware("http")
async def prometheus_middleware(request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - start
    if request.url.path != "/metrics":
        REQUEST_COUNT.labels(APP_NAME, request.method, request.url.path, str(response.status_code)).inc()
        REQUEST_LATENCY.labels(APP_NAME, request.url.path).observe(elapsed)
    return response


@app.get("/healthz")
def healthz():
    return {"status": "ok", "service": APP_NAME}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/api/auth/login")
def login(payload: LoginRequest):
    user = USERS.get(payload.email.strip().lower())
    if not user or user["password"] != payload.password:
        LOGINS_TOTAL.labels("failure").inc()
        raise HTTPException(status_code=401, detail="Invalid email or password")

    now = int(time.time())
    token = jwt.encode(
        {
            "sub": user["user_id"],
            "email": payload.email.strip().lower(),
            "name": user["name"],
            "iat": now,
            "exp": now + 86400,
        },
        JWT_SECRET,
        algorithm=JWT_ALGORITHM,
    )
    LOGINS_TOTAL.labels("success").inc()
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "user_id": user["user_id"],
            "name": user["name"],
            "email": payload.email.strip().lower(),
        },
    }


@app.get("/api/auth/me")
def me(authorization: Optional[str] = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    token = authorization.split(" ", 1)[1]
    try:
        claims = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return {
            "user_id": claims["sub"],
            "email": claims["email"],
            "name": claims["name"],
        }
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired token") from exc

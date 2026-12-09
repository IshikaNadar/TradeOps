import os
import time
import uuid
from typing import Optional

import jwt
import psycopg
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel

APP_NAME = "risk-audit-service"
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://tradops:tradops-pg-password@postgres.tradops.svc.cluster.local:5432/tradops",
)
JWT_SECRET = os.getenv("JWT_SECRET", "tradops-dev-secret-change-in-prod")
JWT_ALGORITHM = "HS256"
MAX_ORDER_QTY = int(os.getenv("MAX_ORDER_QTY", "500"))
MAX_ORDER_VALUE_INR = float(os.getenv("MAX_ORDER_VALUE_INR", "250000"))

app = FastAPI(title="TradOps Pre-Trade Risk & Audit Service", version="1.0.0")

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
RISK_CHECKS_TOTAL = Counter(
    "tradops_risk_checks_total",
    "Total pre-trade risk evaluations",
    ["result", "rule"],
)

_schema_initialized = False


def _get_conn():
    global _schema_initialized
    conn = psycopg.connect(DATABASE_URL, autocommit=False)
    if not _schema_initialized:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_logs (
                    event_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    symbol TEXT,
                    details TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    created_at BIGINT NOT NULL
                );
                """
            )
        conn.commit()
        _schema_initialized = True
    return conn


def _get_user_id(authorization: Optional[str]) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    token = authorization.split(" ", 1)[1]
    try:
        claims = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return str(claims["sub"])
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired token") from exc


def _write_audit(user_id: str, event_type: str, symbol: Optional[str], details: str, outcome: str):
    event_id = f"AUD-{uuid.uuid4().hex[:8].upper()}"
    now = int(time.time())
    with _get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO audit_logs (event_id, user_id, event_type, symbol, details, outcome, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (event_id, user_id, event_type, symbol, details, outcome, now),
            )
        conn.commit()
    return event_id


class RiskCheckRequest(BaseModel):
    user_id: str
    symbol: str
    side: str
    quantity: int
    price: float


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


@app.get("/api/risk/limits")
def get_limits():
    return {
        "max_order_qty": MAX_ORDER_QTY,
        "max_order_value_inr": MAX_ORDER_VALUE_INR,
    }


@app.post("/api/risk/check")
def check_risk(payload: RiskCheckRequest):
    sym = payload.symbol.upper().strip()
    side = payload.side.upper().strip()
    order_value = round(payload.quantity * payload.price, 2)

    approved = True
    rule = "PASS"
    reason = "Within RMS limits"

    if payload.quantity > MAX_ORDER_QTY:
        approved = False
        rule = "MAX_QTY_EXCEEDED"
        reason = f"Quantity {payload.quantity} exceeds RMS limit of {MAX_ORDER_QTY} shares"
    elif order_value > MAX_ORDER_VALUE_INR:
        approved = False
        rule = "MAX_VALUE_EXCEEDED"
        reason = f"Order value ₹{order_value:,.2f} exceeds RMS limit of ₹{MAX_ORDER_VALUE_INR:,.2f}"

    outcome = "APPROVED" if approved else "BLOCKED"
    RISK_CHECKS_TOTAL.labels(outcome, rule).inc()
    event_id = _write_audit(
        payload.user_id,
        "PRE_TRADE_RISK",
        sym,
        f"{side} {payload.quantity} {sym} @ ₹{payload.price:.2f} (₹{order_value:,.2f}) -> {reason}",
        outcome,
    )
    return {
        "approved": approved,
        "outcome": outcome,
        "rule": rule,
        "reason": reason,
        "audit_event_id": event_id,
    }


@app.get("/api/audit/logs")
def get_audit_logs(authorization: Optional[str] = Header(default=None)):
    user_id = _get_user_id(authorization)
    with _get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT event_id, event_type, symbol, details, outcome, created_at
                FROM audit_logs
                WHERE user_id = %s
                ORDER BY created_at DESC
                LIMIT 30
                """,
                (user_id,),
            )
            rows = cur.fetchall()
    return {
        "logs": [
            {
                "event_id": r[0],
                "event_type": r[1],
                "symbol": r[2],
                "details": r[3],
                "outcome": r[4],
                "created_at": r[5],
            }
            for r in rows
        ]
    }

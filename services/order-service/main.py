import os
import time
import uuid
from typing import Optional

import httpx
import jwt
import psycopg
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel

APP_NAME = "order-service"
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://tradops:tradops@postgres:5432/tradops")
MARKET_SERVICE_URL = os.getenv("MARKET_SERVICE_URL", "http://market-service:8080")
PORTFOLIO_SERVICE_URL = os.getenv("PORTFOLIO_SERVICE_URL", "http://portfolio-service:8080")
RISK_SERVICE_URL = os.getenv(
    "RISK_SERVICE_URL",
    "http://risk-audit-service.tradops-compliance.svc.cluster.local:80",
)
JWT_SECRET = os.getenv("JWT_SECRET", "tradops-dev-secret-change-in-prod")
JWT_ALGORITHM = "HS256"

app = FastAPI(title="TradOps Order Service", version="1.0.0")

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
ORDERS_TOTAL = Counter(
    "tradops_orders_total",
    "Total orders processed",
    ["side", "status"],
)
ORDER_VALUE = Counter(
    "tradops_order_value_inr_total",
    "Cumulative INR value of filled orders",
    ["side"],
)

_schema_initialized = False


def _get_conn():
    global _schema_initialized
    conn = psycopg.connect(DATABASE_URL, autocommit=False)
    if not _schema_initialized:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS orders (
                    order_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    order_type TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    executed_price DOUBLE PRECISION NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT,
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


class OrderRequest(BaseModel):
    symbol: str
    side: str
    quantity: int
    order_type: str = "MARKET"
    limit_price: Optional[float] = None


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


@app.get("/api/orders")
def list_orders(authorization: Optional[str] = Header(default=None)):
    user_id = _get_user_id(authorization)
    with _get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT order_id, symbol, side, order_type, quantity, executed_price, status, reason, created_at
                FROM orders
                WHERE user_id = %s
                ORDER BY created_at DESC
                LIMIT 50
                """,
                (user_id,),
            )
            rows = cur.fetchall()
    return {
        "orders": [
            {
                "order_id": r[0],
                "symbol": r[1],
                "side": r[2],
                "order_type": r[3],
                "quantity": r[4],
                "executed_price": round(float(r[5]), 2),
                "status": r[6],
                "reason": r[7],
                "created_at": r[8],
            }
            for r in rows
        ]
    }


@app.post("/api/orders")
def place_order(payload: OrderRequest, authorization: Optional[str] = Header(default=None)):
    user_id = _get_user_id(authorization)
    sym = payload.symbol.upper().strip()
    side = payload.side.upper().strip()
    order_type = payload.order_type.upper().strip()

    if side not in ("BUY", "SELL"):
        raise HTTPException(status_code=400, detail="side must be BUY or SELL")
    if payload.quantity <= 0:
        raise HTTPException(status_code=400, detail="quantity must be > 0")

    try:
        quote_resp = httpx.get(f"{MARKET_SERVICE_URL}/api/market/quotes/{sym}", timeout=3.0)
        if quote_resp.status_code != 200:
            raise HTTPException(status_code=404, detail=f"Symbol {sym} not available")
        ltp = float(quote_resp.json()["ltp"])
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Market service unavailable") from exc

    exec_price = payload.limit_price if (order_type == "LIMIT" and payload.limit_price) else ltp
    order_id = f"ORD-{uuid.uuid4().hex[:8].upper()}"
    now = int(time.time())
    status = "FILLED"
    reason = None

    # Cross-namespace Pre-Trade Risk check (tradops -> tradops-compliance)
    try:
        risk_resp = httpx.post(
            f"{RISK_SERVICE_URL}/api/risk/check",
            json={
                "user_id": user_id,
                "symbol": sym,
                "side": side,
                "quantity": payload.quantity,
                "price": exec_price,
            },
            timeout=3.0,
        )
        if risk_resp.status_code == 200:
            risk_data = risk_resp.json()
            if not risk_data.get("approved", True):
                status = "REJECTED"
                reason = risk_data.get("reason", "Blocked by pre-trade risk check")
    except Exception:
        pass

    if status == "FILLED":
        settle_resp = httpx.post(
            f"{PORTFOLIO_SERVICE_URL}/api/portfolio/settle",
            json={
                "user_id": user_id,
                "symbol": sym,
                "side": side,
                "quantity": payload.quantity,
                "price": exec_price,
            },
            timeout=5.0,
        )
        if settle_resp.status_code != 200:
            status = "REJECTED"
            reason = settle_resp.json().get("detail", "Settlement rejected")

    with _get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO orders (order_id, user_id, symbol, side, order_type, quantity, executed_price, status, reason, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (order_id, user_id, sym, side, order_type, payload.quantity, exec_price, status, reason, now),
            )
        conn.commit()

    ORDERS_TOTAL.labels(side, status).inc()
    if status == "FILLED":
        ORDER_VALUE.labels(side).inc(payload.quantity * exec_price)

    return {
        "order_id": order_id,
        "symbol": sym,
        "side": side,
        "order_type": order_type,
        "quantity": payload.quantity,
        "executed_price": round(exec_price, 2),
        "status": status,
        "reason": reason,
        "created_at": now,
    }

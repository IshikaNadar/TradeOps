import os
import time
from typing import Optional

import httpx
import jwt
import psycopg
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel

APP_NAME = "portfolio-service"
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://tradops:tradops@postgres:5432/tradops")
MARKET_SERVICE_URL = os.getenv("MARKET_SERVICE_URL", "http://market-service:8080")
JWT_SECRET = os.getenv("JWT_SECRET", "tradops-dev-secret-change-in-prod")
JWT_ALGORITHM = "HS256"
DEFAULT_STARTING_MARGIN = 500000.0

app = FastAPI(title="TradOps Portfolio Service", version="1.0.0")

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
MARGIN_GAUGE = Gauge(
    "tradops_portfolio_margin_inr",
    "Available margin in INR per user",
    ["user_id"],
)

_schema_initialized = False


def _get_conn():
    global _schema_initialized
    conn = psycopg.connect(DATABASE_URL, autocommit=False)
    if not _schema_initialized:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS wallets (
                    user_id TEXT PRIMARY KEY,
                    available_margin DOUBLE PRECISION NOT NULL
                );
                CREATE TABLE IF NOT EXISTS holdings (
                    user_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    avg_price DOUBLE PRECISION NOT NULL,
                    PRIMARY KEY (user_id, symbol)
                );
                """
            )
        conn.commit()
        _schema_initialized = True
    return conn


def _ensure_wallet(cur, user_id: str) -> float:
    cur.execute(
        "INSERT INTO wallets (user_id, available_margin) VALUES (%s, %s) ON CONFLICT (user_id) DO NOTHING",
        (user_id, DEFAULT_STARTING_MARGIN),
    )
    cur.execute("SELECT available_margin FROM wallets WHERE user_id = %s", (user_id,))
    row = cur.fetchone()
    return float(row[0])


def _get_user_id(authorization: Optional[str]) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    token = authorization.split(" ", 1)[1]
    try:
        claims = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return str(claims["sub"])
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired token") from exc


class SettleRequest(BaseModel):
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


@app.get("/api/portfolio")
def get_portfolio(authorization: Optional[str] = Header(default=None)):
    user_id = _get_user_id(authorization)
    with _get_conn() as conn:
        with conn.cursor() as cur:
            margin = _ensure_wallet(cur, user_id)
            cur.execute(
                "SELECT symbol, quantity, avg_price FROM holdings WHERE user_id = %s AND quantity > 0 ORDER BY symbol",
                (user_id,),
            )
            rows = cur.fetchall()
        conn.commit()

    live_prices = {}
    try:
        resp = httpx.get(f"{MARKET_SERVICE_URL}/api/market/quotes", timeout=2.0)
        if resp.status_code == 200:
            for q in resp.json().get("quotes", []):
                live_prices[q["symbol"]] = q["ltp"]
    except Exception:
        pass

    holdings = []
    total_pnl = 0.0
    total_current_value = 0.0
    for sym, qty, avg_price in rows:
        ltp = float(live_prices.get(sym, avg_price))
        pnl = round((ltp - avg_price) * qty, 2)
        total_pnl += pnl
        total_current_value += ltp * qty
        holdings.append(
            {
                "symbol": sym,
                "quantity": qty,
                "avg_price": round(avg_price, 2),
                "ltp": round(ltp, 2),
                "pnl": pnl,
            }
        )

    MARGIN_GAUGE.labels(user_id).set(margin)
    return {
        "user_id": user_id,
        "available_margin": round(margin, 2),
        "holdings_value": round(total_current_value, 2),
        "total_pnl": round(total_pnl, 2),
        "holdings": holdings,
    }


@app.post("/api/portfolio/settle")
def settle_trade(payload: SettleRequest):
    side = payload.side.upper()
    sym = payload.symbol.upper()
    if payload.quantity <= 0 or payload.price <= 0:
        raise HTTPException(status_code=400, detail="Quantity and price must be positive")
    if side not in ("BUY", "SELL"):
        raise HTTPException(status_code=400, detail="Side must be BUY or SELL")

    trade_value = payload.quantity * payload.price
    with _get_conn() as conn:
        with conn.cursor() as cur:
            margin = _ensure_wallet(cur, payload.user_id)
            cur.execute(
                "SELECT quantity, avg_price FROM holdings WHERE user_id = %s AND symbol = %s FOR UPDATE",
                (payload.user_id, sym),
            )
            existing = cur.fetchone()
            cur_qty = int(existing[0]) if existing else 0
            cur_avg = float(existing[1]) if existing else 0.0

            if side == "BUY":
                if margin < trade_value:
                    raise HTTPException(status_code=400, detail="Insufficient margin")
                new_margin = margin - trade_value
                new_qty = cur_qty + payload.quantity
                new_avg = ((cur_qty * cur_avg) + trade_value) / new_qty
                cur.execute(
                    """
                    INSERT INTO holdings (user_id, symbol, quantity, avg_price)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (user_id, symbol)
                    DO UPDATE SET quantity = EXCLUDED.quantity, avg_price = EXCLUDED.avg_price
                    """,
                    (payload.user_id, sym, new_qty, new_avg),
                )
            else:
                if cur_qty < payload.quantity:
                    raise HTTPException(status_code=400, detail="Insufficient holdings to sell")
                new_margin = margin + trade_value
                new_qty = cur_qty - payload.quantity
                if new_qty == 0:
                    cur.execute(
                        "DELETE FROM holdings WHERE user_id = %s AND symbol = %s",
                        (payload.user_id, sym),
                    )
                else:
                    cur.execute(
                        "UPDATE holdings SET quantity = %s WHERE user_id = %s AND symbol = %s",
                        (new_qty, payload.user_id, sym),
                    )

            cur.execute(
                "UPDATE wallets SET available_margin = %s WHERE user_id = %s",
                (new_margin, payload.user_id),
            )
        conn.commit()

    MARGIN_GAUGE.labels(payload.user_id).set(new_margin)
    return {"status": "SETTLED", "available_margin": round(new_margin, 2)}

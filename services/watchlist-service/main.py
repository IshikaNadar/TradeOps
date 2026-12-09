import os
import time
from typing import Optional

import jwt
import psycopg
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel

APP_NAME = "watchlist-service"
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://tradops:tradops-pg-password@postgres.tradops.svc.cluster.local:5432/tradops",
)
JWT_SECRET = os.getenv("JWT_SECRET", "tradops-dev-secret-change-in-prod")
JWT_ALGORITHM = "HS256"
SUPPORTED_SYMBOLS = {"RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "ZOMATO"}

app = FastAPI(title="TradOps Watchlist & Price Alerts Service", version="1.0.0")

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
WATCHLIST_MUTATIONS = Counter(
    "tradops_watchlist_mutations_total",
    "Total watchlist add/remove actions",
    ["action"],
)

_schema_initialized = False


def _get_conn():
    global _schema_initialized
    conn = psycopg.connect(DATABASE_URL, autocommit=False)
    if not _schema_initialized:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS watchlists (
                    user_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    target_alert_price DOUBLE PRECISION,
                    created_at BIGINT NOT NULL,
                    PRIMARY KEY (user_id, symbol)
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


class WatchlistItemRequest(BaseModel):
    symbol: str
    target_alert_price: Optional[float] = None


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


@app.get("/api/watchlist")
def list_watchlist(authorization: Optional[str] = Header(default=None)):
    user_id = _get_user_id(authorization)
    with _get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT symbol, target_alert_price, created_at FROM watchlists WHERE user_id = %s ORDER BY created_at DESC",
                (user_id,),
            )
            rows = cur.fetchall()
            if not rows:
                now = int(time.time())
                for sym in ("RELIANCE", "TCS", "INFY"):
                    cur.execute(
                        "INSERT INTO watchlists (user_id, symbol, target_alert_price, created_at) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
                        (user_id, sym, None, now),
                    )
                conn.commit()
                cur.execute(
                    "SELECT symbol, target_alert_price, created_at FROM watchlists WHERE user_id = %s ORDER BY created_at DESC",
                    (user_id,),
                )
                rows = cur.fetchall()
    return {
        "items": [
            {"symbol": r[0], "target_alert_price": r[1], "created_at": r[2]}
            for r in rows
        ]
    }


@app.post("/api/watchlist")
def upsert_watchlist(payload: WatchlistItemRequest, authorization: Optional[str] = Header(default=None)):
    user_id = _get_user_id(authorization)
    sym = payload.symbol.upper().strip()
    if sym not in SUPPORTED_SYMBOLS:
        raise HTTPException(status_code=400, detail=f"Unsupported symbol {sym}")

    now = int(time.time())
    with _get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO watchlists (user_id, symbol, target_alert_price, created_at)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (user_id, symbol)
                DO UPDATE SET target_alert_price = EXCLUDED.target_alert_price
                """,
                (user_id, sym, payload.target_alert_price, now),
            )
        conn.commit()
    WATCHLIST_MUTATIONS.labels("upsert").inc()
    return {"status": "SAVED", "symbol": sym, "target_alert_price": payload.target_alert_price}


@app.delete("/api/watchlist/{symbol}")
def remove_watchlist(symbol: str, authorization: Optional[str] = Header(default=None)):
    user_id = _get_user_id(authorization)
    sym = symbol.upper().strip()
    with _get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM watchlists WHERE user_id = %s AND symbol = %s", (user_id, sym))
        conn.commit()
    WATCHLIST_MUTATIONS.labels("delete").inc()
    return {"status": "REMOVED", "symbol": sym}

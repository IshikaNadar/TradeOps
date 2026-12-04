import json
import os
import random
import time

import redis
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

APP_NAME = "market-service"
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")

app = FastAPI(title="TradOps Market Data Service", version="1.0.0")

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
QUOTE_TICKS = Counter(
    "tradops_quote_ticks_total",
    "Total quote ticks served",
    ["symbol"],
)

BASE_QUOTES = {
    "RELIANCE": {"name": "Reliance Industries Ltd", "exchange": "NSE", "open": 2940.0, "ltp": 2954.25},
    "TCS": {"name": "Tata Consultancy Services", "exchange": "NSE", "open": 4120.0, "ltp": 4148.60},
    "INFY": {"name": "Infosys Ltd", "exchange": "NSE", "open": 1865.0, "ltp": 1852.40},
    "HDFCBANK": {"name": "HDFC Bank Ltd", "exchange": "NSE", "open": 1715.0, "ltp": 1728.90},
    "ICICIBANK": {"name": "ICICI Bank Ltd", "exchange": "NSE", "open": 1278.0, "ltp": 1291.15},
    "ZOMATO": {"name": "Zomato Ltd", "exchange": "NSE", "open": 262.0, "ltp": 268.75},
}

try:
    redis_client = redis.Redis.from_url(REDIS_URL, decode_responses=True, socket_connect_timeout=1)
except Exception:
    redis_client = None


def _tick_quotes():
    quotes = {}
    if redis_client is not None:
        try:
            cached = redis_client.get("tradops:quotes")
            if cached:
                quotes = json.loads(cached)
        except Exception:
            pass

    if not quotes:
        quotes = {sym: dict(data) for sym, data in BASE_QUOTES.items()}

    updated = {}
    for sym, q in quotes.items():
        pct_move = random.uniform(-0.0025, 0.0025)
        new_ltp = round(max(1.0, q["ltp"] * (1 + pct_move)), 2)
        change = round(new_ltp - q["open"], 2)
        change_pct = round((change / q["open"]) * 100, 2)
        updated[sym] = {
            "symbol": sym,
            "name": q["name"],
            "exchange": q["exchange"],
            "open": q["open"],
            "ltp": new_ltp,
            "change": change,
            "change_pct": change_pct,
            "updated_at": int(time.time()),
        }
        QUOTE_TICKS.labels(sym).inc()

    if redis_client is not None:
        try:
            redis_client.set("tradops:quotes", json.dumps(updated), ex=10)
        except Exception:
            pass

    return updated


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


@app.get("/api/market/quotes")
def get_quotes():
    quotes = _tick_quotes()
    return {"quotes": list(quotes.values())}


@app.get("/api/market/quotes/{symbol}")
def get_quote(symbol: str):
    sym = symbol.upper()
    quotes = _tick_quotes()
    if sym not in quotes:
        raise HTTPException(status_code=404, detail=f"Symbol {sym} not found")
    return quotes[sym]

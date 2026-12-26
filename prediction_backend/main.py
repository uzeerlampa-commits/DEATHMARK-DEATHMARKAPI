import json, os, threading, time, logging, math, statistics
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Optional
import requests
import psycopg2
from psycopg2.extras import Json, RealDictCursor
from fastapi import FastAPI, Header, HTTPException, Query

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("wingo-backend")
DB_URL = os.environ["DATABASE_URL"]
API_KEY = os.getenv("BACKEND_API_KEY", "")
HISTORY_URL = os.getenv("WINGO_HISTORY_URL", "https://draw.ar-lottery01.com/WinGo/WinGo_1M/GetHistoryIssuePage.json")
POLL_SECONDS = int(os.getenv("POLL_SECONDS", "60"))
PAGE_SIZE = int(os.getenv("PAGE_SIZE", "100"))
MAX_PAGES_PER_SYNC = int(os.getenv("MAX_PAGES_PER_SYNC", "1000"))
stop_event = threading.Event()

def db():
    return psycopg2.connect(DB_URL, connect_timeout=10)

def init_db():
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
        CREATE TABLE IF NOT EXISTS wingo_results (
          issue TEXT PRIMARY KEY, digit SMALLINT NOT NULL CHECK (digit BETWEEN 0 AND 9),
          side TEXT NOT NULL, raw JSONB NOT NULL, source_page INTEGER NOT NULL,
          fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), drawn_at TIMESTAMPTZ
        );
        CREATE INDEX IF NOT EXISTS idx_wingo_results_fetched ON wingo_results(fetched_at DESC);
        CREATE TABLE IF NOT EXISTS wingo_predictions (
          id BIGSERIAL PRIMARY KEY, target_issue TEXT, digit SMALLINT NOT NULL,
          side TEXT NOT NULL, method TEXT NOT NULL, confidence REAL NOT NULL,
          sample_size INTEGER NOT NULL, features JSONB NOT NULL,
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), actual_digit SMALLINT,
          outcome TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_wingo_predictions_created ON wingo_predictions(created_at DESC);
        """)
    log.info("PostgreSQL tables ready")

def parse_rows(payload):
    data = payload.get("data") or {}
    rows = data.get("list") or data.get("records") or []
    return rows if isinstance(rows, list) else []

def parse_issue(row):
    v = row.get("issueNumber", row.get("issue", row.get("period")))
    return str(v).strip() if v is not None else None

def parse_digit(row):
    v = row.get("number", row.get("result", row.get("openNumber", "")))
    digits = "".join(c for c in str(v) if c.isdigit())
    return int(digits[-1]) if digits else None

def sync_history():
    total = 0
    for page in range(1, MAX_PAGES_PER_SYNC + 1):
        response = requests.get(HISTORY_URL, params={"pageNo": page, "pageSize": PAGE_SIZE},
          headers={"User-Agent":"Mozilla/5.0","Accept":"application/json, text/plain, */*",
                   "Referer":"https://draw.ar-lottery01.com/"}, timeout=20)
        response.raise_for_status()
        payload = response.json()
        rows = parse_rows(payload if isinstance(payload, dict) else {})
        if not rows:
            break
        batch = []
        for row in rows:
            issue, digit = parse_issue(row), parse_digit(row)
            if issue and digit is not None:
                batch.append((issue, digit, "BIG" if digit >= 5 else "SMALL", Json(row), page))
        if batch:
            with db() as conn, conn.cursor() as cur:
                cur.executemany("""
                  INSERT INTO wingo_results(issue,digit,side,raw,source_page)
                  VALUES(%s,%s,%s,%s,%s) ON CONFLICT(issue) DO UPDATE
                  SET digit=EXCLUDED.digit, side=EXCLUDED.side, raw=EXCLUDED.raw
                  WHERE wingo_results.digit IS DISTINCT FROM EXCLUDED.digit
                """, batch)
                total += cur.rowcount
        # Do not stop on a short page: upstream may cap page size below PAGE_SIZE.
        # Continue until an actually empty page is returned.
    return total

def sync_loop():
    while not stop_event.is_set():
        try:
            n = sync_history()
            log.info("History sync complete; inserted/updated rows=%s", n)
        except Exception:
            log.exception("Wingo history sync failed")
        stop_event.wait(POLL_SECONDS)

def auth(x_api_key):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(401, "Invalid API key")

def load_digits(limit=5000):
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT issue,digit,side FROM wingo_results ORDER BY issue DESC LIMIT %s", (limit,))
        return cur.fetchall()

@asynccontextmanager
async def lifespan(app):
    init_db()
    worker = threading.Thread(target=sync_loop, daemon=True)
    worker.start()
    yield
    stop_event.set()
    worker.join(timeout=2)

app=FastAPI(title="Wingo Historical Analytics Backend", version="1.0.0", lifespan=lifespan)

@app.get("/")
def root():
    return {"service":"Wingo Historical Analytics Backend","status":"ok","docs":"/docs",
            "endpoints":["/health","/sync","/stats","/history","/analytics"]}

@app.get("/health")
def health():
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM wingo_results")
        count=cur.fetchone()[0]
    return {"status":"ok","database":"connected","saved_results":count}

@app.post("/sync")
def manual_sync(x_api_key: Optional[str]=Header(default=None)):
    auth(x_api_key)
    try: return {"status":"ok","inserted_or_updated":sync_history()}
    except Exception as e: raise HTTPException(502, str(e))

@app.get("/stats")
def stats():
    with db() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT COUNT(*) AS total, MIN(issue) AS oldest_issue, MAX(issue) AS newest_issue, MAX(fetched_at) AS last_sync FROM wingo_results")
        result=cur.fetchone()
        cur.execute("SELECT side,COUNT(*) AS count FROM wingo_results GROUP BY side")
        result["side_counts"]={r["side"]:r["count"] for r in cur.fetchall()}
        cur.execute("SELECT COUNT(*) AS total FROM wingo_predictions")
        result["predictions"]=cur.fetchone()["total"]
    return result

@app.get("/history")
def history(limit:int=Query(100,ge=1,le=5000), offset:int=Query(0,ge=0)):
    with db() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT issue,digit,side,fetched_at,source_page FROM wingo_results ORDER BY issue DESC LIMIT %s OFFSET %s",(limit,offset))
        rows=cur.fetchall()
    return {"count":len(rows),"limit":limit,"offset":offset,"results":rows}

@app.get("/predict")
def predict(issue:Optional[str]=None, x_api_key:Optional[str]=Header(default=None)):
    raise HTTPException(410, "Predictive betting endpoint is disabled. Use /analytics for historical statistics.")

@app.get("/analytics")
def analytics(x_api_key:Optional[str]=Header(default=None)):
    auth(x_api_key)
    try:
        response = requests.get(
            HISTORY_URL,
            params={"pageNo":1,"pageSize":10},
            headers={"User-Agent":"Mozilla/5.0","Accept":"application/json, text/plain, */*",
                     "Referer":"https://draw.ar-lottery01.com/"},
            timeout=15
        )
        response.raise_for_status()
        payload = response.json()
        source_rows = parse_rows(payload if isinstance(payload, dict) else {})
    except Exception as e:
        log.exception("Live Wingo latest-10 fetch failed")
        raise HTTPException(502, f"Could not fetch latest Wingo results: {str(e)}")

    parsed = []
    for row in source_rows[:10]:
        issue = parse_issue(row)
        digit = parse_digit(row)
        if issue and digit is not None:
            parsed.append({
                "issue":issue,
                "digit":digit,
                "side":"BIG" if digit >= 5 else "SMALL",
                "parity":"EVEN" if digit % 2 == 0 else "ODD",
                "color":row.get("color"),
                "premium":row.get("premium")
            })
    if len(parsed) < 10:
        raise HTTPException(502, f"Wingo API returned only {len(parsed)} valid results; expected 10")

    values = [r["digit"] for r in parsed]  # newest first
    chronological = list(reversed(values))
    n = len(values)
    mean = statistics.fmean(values)
    stdev = statistics.pstdev(values)
    even = sum(v % 2 == 0 for v in values)
    odd = n - even
    big = sum(v >= 5 for v in values)
    small = n - big
    x_mean = (n - 1) / 2
    y_mean = statistics.fmean(chronological)
    denom = sum((i - x_mean) ** 2 for i in range(n))
    slope = sum((i - x_mean) * (v - y_mean) for i,v in enumerate(chronological)) / denom if denom else 0.0
    weights = list(range(n, 0, -1))
    weighted_mean = sum(v*w for v,w in zip(values,weights)) / sum(weights)
    deltas = [chronological[i] - chronological[i-1] for i in range(1,n)]
    latest_side = "BIG" if values[0] >= 5 else "SMALL"
    streak = 0
    for v in values:
        if ("BIG" if v >= 5 else "SMALL") != latest_side:
            break
        streak += 1

    return {
        "source":HISTORY_URL,
        "source_page":1,
        "sample_size":n,
        "results":parsed,
        "analysis":{
            "digit_frequency":{str(d):values.count(d) for d in range(10)},
            "big_small":{"BIG":big,"SMALL":small},
            "even_odd":{"EVEN":even,"ODD":odd},
            "mean":round(mean,4),
            "population_std_dev":round(stdev,4),
            "slope_estimator":round(slope,6),
            "weighted_recent_digit_mean":round(weighted_mean,4),
            "trend_momentum_mean_digit_change":round(statistics.fmean(deltas),4) if deltas else 0,
            "latest_side_streak":{"side":latest_side,"length":streak},
            "recent_absolute_gaps":[abs(values[i]-values[i+1]) for i in range(n-1)]
        },
        "notice":"Descriptive analysis of the latest 10 API results only; it does not predict the next result or provide a betting signal."
    }

@app.post("/result/{issue}")
def settle(issue:str, digit:int=Query(...,ge=0,le=9), x_api_key:Optional[str]=Header(default=None)):
    auth(x_api_key)
    with db() as conn, conn.cursor() as cur:
        cur.execute("UPDATE wingo_predictions SET actual_digit=%s,outcome=CASE WHEN digit=%s THEN 'WIN' ELSE 'LOSS' END WHERE target_issue=%s AND actual_digit IS NULL",(digit,digit,issue))
        changed=cur.rowcount
    return {"issue":issue,"settled_predictions":changed,"actual_digit":digit}

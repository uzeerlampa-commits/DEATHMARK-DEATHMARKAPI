import json, os, threading, time, logging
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

def build_prediction(target_issue=None):
    rows = load_digits(5000)
    if len(rows) < 20:
        raise HTTPException(503, f"Need at least 20 saved results; currently {len(rows)}")
    # API is newest-first. Use frequency, recent form and last-digit transition counts.
    digits = [int(r[1]) for r in rows]
    sides = ["BIG" if d >= 5 else "SMALL" for d in digits]
    recent = digits[:100]
    freq = [recent.count(d) for d in range(10)]
    transition = [0] * 10
    last = digits[0]
    for a, b in zip(digits[1:501], digits[:500]):
        if a == last:
            transition[b] += 1
    # Blend full recent digit frequency with conditional transition evidence.
    scores = []
    for d in range(10):
        score = 0.65 * (freq[d] / max(1, len(recent))) + 0.35 * (transition[d] / max(1, sum(transition)))
        scores.append(score)
    # Deterministic tie-break by recency; never claim certainty.
    ranked = sorted(range(10), key=lambda d: (scores[d], -recent.index(d) if d in recent else -999), reverse=True)
    digit = ranked[0]
    confidence = min(0.35, max(0.05, scores[digit]))
    features = {"history_count":len(rows), "recent_100_frequency":freq,
                "last_digit":last, "transition_counts":transition,
                "model":"frequency+last-digit-transition"}
    return {"target_issue":target_issue,"digit":digit,"side":"BIG" if digit>=5 else "SMALL",
            "method":"history-frequency-transition-v1","confidence":round(confidence,4),
            "sample_size":len(rows),"features":features,
            "warning":"Statistical estimate only; lottery outcomes are random and no win is guaranteed."}

@asynccontextmanager
async def lifespan(app):
    init_db()
    worker = threading.Thread(target=sync_loop, daemon=True)
    worker.start()
    yield
    stop_event.set()
    worker.join(timeout=2)

app=FastAPI(title="Wingo History & Prediction Backend", version="1.0.0", lifespan=lifespan)

@app.get("/")
def root():
    return {"service":"Wingo History & Prediction Backend","status":"ok","docs":"/docs",
            "endpoints":["/health","/sync","/stats","/history","/predict","/predictions"]}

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
    auth(x_api_key)
    result=build_prediction(issue)
    with db() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO wingo_predictions(target_issue,digit,side,method,confidence,sample_size,features) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id",
          (issue,result["digit"],result["side"],result["method"],result["confidence"],result["sample_size"],Json(result["features"])))
        result["prediction_id"]=cur.fetchone()[0]
    return result

@app.get("/predictions")
def predictions(limit:int=Query(100,ge=1,le=1000)):
    with db() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT id,target_issue,digit,side,method,confidence,sample_size,created_at,actual_digit,outcome FROM wingo_predictions ORDER BY id DESC LIMIT %s",(limit,))
        return {"count":cur.rowcount,"predictions":cur.fetchall()}

@app.post("/result/{issue}")
def settle(issue:str, digit:int=Query(...,ge=0,le=9), x_api_key:Optional[str]=Header(default=None)):
    auth(x_api_key)
    with db() as conn, conn.cursor() as cur:
        cur.execute("UPDATE wingo_predictions SET actual_digit=%s,outcome=CASE WHEN digit=%s THEN 'WIN' ELSE 'LOSS' END WHERE target_issue=%s AND actual_digit IS NULL",(digit,digit,issue))
        changed=cur.rowcount
    return {"issue":issue,"settled_predictions":changed,"actual_digit":digit}

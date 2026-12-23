# Wingo History & Prediction Backend

FastAPI + PostgreSQL service. Imports Wingo WinGo 1M history page-by-page (100 records/page) and stores each issue with a unique key. A background worker repeats sync every 60 seconds.

## Endpoints
- GET /health
- GET /stats
- GET /history?limit=100
- GET /predict?issue=...
- GET /predictions
- POST /sync (X-API-Key)
- POST /result/{issue}?digit=7 (X-API-Key)

Set DATABASE_URL, optional BACKEND_API_KEY, WINGO_HISTORY_URL, POLL_SECONDS, PAGE_SIZE and MAX_PAGES_PER_SYNC.

Prediction is a statistical heuristic over saved historical digits, not a guarantee.
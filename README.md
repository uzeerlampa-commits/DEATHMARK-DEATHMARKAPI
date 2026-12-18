# DEATHMARK API

A minimal Flask API scaffold prepared for safe deployment.

## Configuration
Set `API_ACCESS_KEY` in the hosting provider's environment settings. Do not commit secrets.

## Run locally
```bash
pip install -r requirements.txt
gunicorn app:app
```

## Endpoints
- `GET /` or `GET /health` — health check
- `GET /verify` — checks the API key supplied as `X-API-Key` header or `?key=` query parameter

The original archive's account credential files and automated mass-like actions are intentionally not included.

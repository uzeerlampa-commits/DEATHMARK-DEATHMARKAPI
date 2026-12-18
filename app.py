import os
from flask import Flask, jsonify, request

app = Flask(__name__)
API_ACCESS_KEY = os.environ.get("API_ACCESS_KEY", "")

@app.get("/")
@app.get("/health")
def health():
    return jsonify({"status": "ok", "service": "DEATHMARK API"})

@app.get("/verify")
def verify():
    supplied = request.headers.get("X-API-Key") or request.args.get("key", "")
    if not API_ACCESS_KEY:
        return jsonify({"error": "API_ACCESS_KEY is not configured"}), 503
    if supplied != API_ACCESS_KEY:
        return jsonify({"error": "Invalid key"}), 403
    return jsonify({"status": "authorized", "service": "DEATHMARK API"})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "10000")))

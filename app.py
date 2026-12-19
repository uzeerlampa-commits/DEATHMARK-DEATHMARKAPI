import os
from flask import Flask, jsonify, request, render_template_string

app = Flask(__name__)
API_ACCESS_KEY = os.environ.get("API_ACCESS_KEY", "")

WELCOME = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#030b19">
<title>PREDICTOR 5.0</title>
<style>
*{box-sizing:border-box}html,body{margin:0;min-height:100%;font-family:system-ui,-apple-system,Segoe UI,sans-serif;color:#f4faff}
body{min-height:100svh;background:radial-gradient(ellipse at 50% 28%,#07518c 0,#061b36 34%,#020916 78%);overflow-x:hidden}
.grid{position:fixed;inset:0;background-image:linear-gradient(#0877c955 1px,transparent 1px),linear-gradient(90deg,#0877c955 1px,transparent 1px);background-size:54px 54px;mask-image:linear-gradient(to bottom,#000 0%,#000 75%,transparent 100%);opacity:.65;transform:perspective(650px) rotateX(4deg) scale(1.1)}
.wrap{position:relative;z-index:1;max-width:560px;margin:auto;min-height:100svh;padding:70px 26px 48px;display:flex;flex-direction:column}
.logo{margin:95px auto 0;width:230px;height:230px;border-radius:50%;display:grid;place-items:center;background:radial-gradient(circle,#087bda88,transparent 67%);filter:drop-shadow(0 0 24px #009dff88)}
.mark{font-size:116px;line-height:1;text-shadow:0 5px 0 #0755a4,0 0 20px #00baff}
.brand{text-align:center;font-weight:1000;font-style:italic;font-size:clamp(35px,9vw,54px);letter-spacing:-2px;text-shadow:0 3px 0 #063a76,0 0 20px #00aaff}
.brand span{color:#ff2538;display:block;font-size:1.15em;margin-top:-8px}
.welcome{margin-top:44px;font-size:clamp(20px,5vw,27px);font-weight:800;letter-spacing:5px;line-height:1.8;text-shadow:0 0 15px #fff8}
.welcome b{color:#18bfff}
.line{height:5px;width:44%;background:#05c8ff;margin-top:22px;box-shadow:0 0 16px #00aaff}
.bottom{margin-top:auto;text-align:center;padding-top:95px}
.hint{font-size:17px;letter-spacing:1px;margin-bottom:25px}.hint b{color:#00c9ff}
a.btn{display:block;text-decoration:none;border-radius:60px;padding:17px 18px;margin:14px 0;font-size:22px;font-weight:800;letter-spacing:1px;color:white;border:2px solid #078eff;background:linear-gradient(110deg,#0869ee,#08b9df);box-shadow:0 0 24px #008dff44}
a.secondary{background:#03172dbb;color:#62dfff}
footer{text-align:center;color:#75a9c9aa;font-size:11px;margin-top:25px;letter-spacing:2px}
@media(max-height:760px){.wrap{padding-top:30px}.logo{margin-top:30px;width:170px;height:170px}.mark{font-size:86px}.bottom{padding-top:40px}}
</style>
</head>
<body><div class="grid"></div><main class="wrap">
<div class="logo"><div class="mark">☠</div></div>
<div class="brand">PREDICTOR <span>5.0</span></div>
<div class="welcome">WELCOME TO<br>PREDICTOR <b>5.0</b></div><div class="line"></div>
<section class="bottom"><div class="hint">Click below to start the <b>predictor!</b></div>
<a class="btn" href="#status">Let's Start</a>
<a class="btn secondary" href="https://t.me/animeshtrader" target="_blank" rel="noopener">Join Telegram</a>
<div id="status" style="padding:12px;color:#9bdcff">PREDICTOR 5.0 • Welcome page online</div>
<footer>DEATHMARK SYSTEMS</footer></section></main></body></html>"""

@app.get("/")
def home():
    return render_template_string(WELCOME)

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

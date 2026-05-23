from __future__ import annotations

import json
import hmac
import os
import re
from datetime import date
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from plotly.utils import PlotlyJSONEncoder

from market_agent import run_market_agent
from seasonal_overlay import analyze_ticker, parse_as_of, parse_end_date, parse_excluded_years, parse_prediction_models
from ticker_db import connect, enrich_stock, get_facets, refresh_us_listings, search_stocks, seed_if_empty
from trade_tracker import add_trade, close_trade, list_trades, send_daily_trade_report
from walk_forward_check import run_walk_forward_check
from year_match import run_year_match


app = Flask(__name__)
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-on-render")
EXPORT_DIR = Path("exports")
PUBLIC_ENDPOINTS = {
    "login",
    "manifest",
    "service_worker",
    "static",
}


@app.before_request
def require_login():
    if not os.environ.get("APP_PASSWORD"):
        return None
    if request.endpoint in PUBLIC_ENDPOINTS:
        return None
    if session.get("authenticated"):
        return None
    if request.path.startswith("/static/"):
        return None
    if request.path.startswith("/api/"):
        return jsonify({"error": "Connexion requise."}), 401
    return redirect(url_for("login"))


@app.after_request
def add_no_cache_headers(response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


def db():
    conn = connect()
    seed_if_empty(conn)
    return conn


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        password = request.form.get("password", "")
        expected = os.environ.get("APP_PASSWORD", "")
        if expected and hmac.compare_digest(password, expected):
            session["authenticated"] = True
            return redirect(url_for("index"))
        return render_template("login.html", error="Mot de passe incorrect."), 401
    return render_template("login.html", error=None)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/")
def index():
    conn = db()
    facets = get_facets(conn)
    stocks = search_stocks(conn, limit=50)
    conn.close()
    return render_template("index.html", facets=facets, stocks=stocks, today=date.today().isoformat())


@app.get("/api/stocks")
def api_stocks():
    conn = db()
    stocks = search_stocks(
        conn,
        query=request.args.get("q", "").strip(),
        sector=request.args.get("sector", "").strip(),
        industry=request.args.get("industry", "").strip(),
        limit=min(int(request.args.get("limit", 80)), 200),
    )
    facets = get_facets(conn)
    conn.close()
    return jsonify({"stocks": [stock.__dict__ for stock in stocks], "facets": facets})


@app.post("/api/refresh-listings")
def api_refresh_listings():
    conn = db()
    count = refresh_us_listings(conn)
    facets = get_facets(conn)
    conn.close()
    return jsonify({"count": count, "facets": facets})


@app.post("/api/analyze")
def api_analyze():
    payload = request.get_json(force=True)
    ticker = str(payload.get("ticker", "")).strip().upper()
    if not ticker:
        return jsonify({"error": "Choisis un ticker."}), 400

    years = int(payload.get("years", 10))
    min_window = int(payload.get("min_window", 5))
    max_window = int(payload.get("max_window", 30))
    as_of = parse_as_of(payload.get("as_of") or None)
    end_date = parse_end_date(payload.get("end_date") or None, as_of)
    excluded_years = parse_excluded_years(payload.get("excluded_years", []))
    prediction_models = parse_prediction_models(payload.get("prediction_models", ["seasonal"]))

    conn = db()
    stock = enrich_stock(conn, ticker)
    facets = get_facets(conn)
    conn.close()

    try:
        result = analyze_ticker(
            ticker,
            as_of=as_of,
            end_date=end_date,
            years=years,
            min_window=min_window,
            max_window=max_window,
            excluded_years=excluded_years,
            prediction_models=prediction_models,
        )
    except Exception as exc:
        return jsonify({"error": str(exc), "stock": stock.__dict__, "facets": facets}), 400

    return jsonify(
        {
            "stock": stock.__dict__,
            "signals": result.signal_frame.to_dict(orient="records"),
            "trade_plans": result.trade_plans,
            "figure": json.loads(json.dumps(result.figure, cls=PlotlyJSONEncoder)),
            "paths": {
                "years": list(result.path_frame.columns),
                "days": int(result.path_frame.shape[0]),
                "excluded_years": sorted(excluded_years),
                "start_date": as_of.isoformat(),
                "end_date": end_date.isoformat(),
                "year_lengths": {
                    str(year): int(count)
                    for year, count in result.path_frame.count().to_dict().items()
                },
                "prediction_models": prediction_models,
            },
            "facets": facets,
        }
    )


@app.post("/api/walk-forward")
def api_walk_forward():
    payload = request.get_json(force=True)
    ticker = str(payload.get("ticker", "")).strip().upper()
    if not ticker:
        return jsonify({"error": "Choisis un ticker."}), 400

    try:
        as_of = parse_as_of(payload.get("as_of") or None)
        end_date = parse_end_date(payload.get("end_date") or None, as_of)
        years = int(payload.get("years", 10))
        min_window = int(payload.get("min_window", 5))
        max_window = int(payload.get("max_window", 30))
        excluded_years = parse_excluded_years(payload.get("excluded_years", []))
        result = run_walk_forward_check(
            ticker,
            as_of=as_of,
            end_date=end_date,
            years=years,
            min_window=min_window,
            max_window=max_window,
            excluded_years=excluded_years,
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(result)


@app.post("/api/market-agent")
def api_market_agent():
    payload = request.get_json(force=True)
    ticker = str(payload.get("ticker", "")).strip().upper()
    if not ticker:
        return jsonify({"error": "Choisis un ticker."}), 400

    conn = db()
    stock = enrich_stock(conn, ticker)
    conn.close()

    try:
        result = run_market_agent(
            ticker=ticker,
            stock=stock.__dict__,
            signals=payload.get("signals") or [],
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(result)


@app.post("/api/year-match")
def api_year_match():
    payload = request.get_json(force=True)
    ticker = str(payload.get("ticker", "")).strip().upper()
    if not ticker:
        return jsonify({"error": "Choisis un ticker."}), 400

    try:
        as_of = parse_as_of(payload.get("as_of") or None)
        years = int(payload.get("years", 10))
        result = run_year_match(ticker, as_of=as_of, years=years)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(
        {
            **result,
            "figure": json.loads(json.dumps(result["figure"], cls=PlotlyJSONEncoder)),
        }
    )


@app.get("/api/trades")
def api_trades():
    return jsonify({"trades": list_trades("active")})


@app.post("/api/trades")
def api_add_trade():
    payload = request.get_json(force=True)
    ticker = str(payload.get("ticker", "")).strip().upper()
    plan = payload.get("plan") or {}
    if not ticker or not plan:
        return jsonify({"error": "Ticker et plan requis."}), 400
    try:
        trade = add_trade(plan, ticker)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"trade": trade})


@app.post("/api/trades/<int:trade_id>/close")
def api_close_trade(trade_id: int):
    try:
        trade = close_trade(trade_id)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"trade": trade})


@app.post("/api/trades/report")
def api_trade_report():
    payload = request.get_json(silent=True) or {}
    to_email = payload.get("to_email") or "kanwise2020@gmail.com"
    try:
        report = send_daily_trade_report(to_email)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"sent_to": report["sent_to"], "count": len(report["analyses"])})


@app.post("/api/export-text")
def api_export_text():
    payload = request.get_json(force=True)
    filename = safe_export_filename(str(payload.get("filename", "export.txt")))
    text = str(payload.get("text", ""))
    if not text.strip():
        return jsonify({"error": "Aucun texte a exporter."}), 400

    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = EXPORT_DIR / filename
    output_path.write_text(text, encoding="utf-8")
    return jsonify({"filename": filename, "url": f"/exports/{filename}"})


@app.post("/api/export-walk-forward")
def api_export_walk_forward():
    payload = request.get_json(force=True)
    ticker = str(payload.get("ticker", "")).strip().upper()
    if not ticker:
        return jsonify({"error": "Choisis un ticker."}), 400

    try:
        as_of = parse_as_of(payload.get("as_of") or None)
        end_date = parse_end_date(payload.get("end_date") or None, as_of)
        years = int(payload.get("years", 10))
        min_window = int(payload.get("min_window", 5))
        max_window = int(payload.get("max_window", 30))
        excluded_years = parse_excluded_years(payload.get("excluded_years", []))
        result = run_walk_forward_check(
            ticker,
            as_of=as_of,
            end_date=end_date,
            years=years,
            min_window=min_window,
            max_window=max_window,
            excluded_years=excluded_years,
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400

    filename = safe_export_filename(f"{ticker}_walk_forward_{as_of.isoformat()}.txt")
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    (EXPORT_DIR / filename).write_text(result["export_text"], encoding="utf-8")
    return jsonify({
        "filename": filename,
        "url": f"/exports/{filename}",
        "conclusion": result["conclusion"],
        "bytes": len(result["export_text"].encode("utf-8")),
    })


@app.get("/exports/<path:filename>")
def download_export(filename):
    return send_from_directory(EXPORT_DIR, safe_export_filename(filename), as_attachment=True)


@app.get("/manifest.webmanifest")
def manifest():
    return send_from_directory("static", "manifest.webmanifest", mimetype="application/manifest+json")


@app.get("/service-worker.js")
def service_worker():
    response = send_from_directory("static", "service-worker.js", mimetype="application/javascript")
    response.headers["Cache-Control"] = "no-cache"
    return response


def safe_export_filename(filename: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", filename).strip("._")
    if not cleaned:
        return "export.txt"
    return cleaned[:120]


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5050, debug=True)

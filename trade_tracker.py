from __future__ import annotations

import os
import smtplib
import sqlite3
from datetime import date, datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import pandas as pd

from seasonal_overlay import download_prices


TRADE_DB_PATH = Path(os.environ.get("TRADE_DB_PATH", "data/trades.sqlite"))
DEFAULT_ALERT_EMAIL = "kanwise2020@gmail.com"


def connect_trades() -> sqlite3.Connection:
    TRADE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(TRADE_DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker TEXT NOT NULL,
            side TEXT NOT NULL,
            entry_date TEXT NOT NULL,
            exit_date TEXT NOT NULL,
            entry_price REAL NOT NULL,
            target_price REAL NOT NULL,
            stop_price REAL NOT NULL,
            potential_gain_pct REAL,
            risk_pct REAL,
            thesis TEXT,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def add_trade(plan: dict[str, Any], ticker: str) -> dict[str, Any]:
    now = datetime.utcnow().isoformat(timespec="seconds")
    conn = connect_trades()
    cur = conn.execute(
        """
        INSERT INTO trades (
            ticker, side, entry_date, exit_date, entry_price, target_price, stop_price,
            potential_gain_pct, risk_pct, thesis, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
        """,
        (
            ticker.upper(),
            str(plan["side"]).upper(),
            str(plan["entry_date"]),
            str(plan["exit_date"]),
            float(plan["ideal_entry"]),
            float(plan["optimal_exit"]),
            float(plan["stop_price"]),
            nullable_float(plan.get("potential_gain_pct")),
            nullable_float(plan.get("risk_pct")),
            str(plan.get("thesis") or ""),
            now,
            now,
        ),
    )
    conn.commit()
    trade = get_trade(cur.lastrowid, conn)
    conn.close()
    return trade


def list_trades(status: str = "active") -> list[dict[str, Any]]:
    conn = connect_trades()
    rows = conn.execute(
        "SELECT * FROM trades WHERE status = ? ORDER BY created_at DESC",
        (status,),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def close_trade(trade_id: int) -> dict[str, Any]:
    now = datetime.utcnow().isoformat(timespec="seconds")
    conn = connect_trades()
    conn.execute("UPDATE trades SET status = 'closed', updated_at = ? WHERE id = ?", (now, trade_id))
    conn.commit()
    trade = get_trade(trade_id, conn)
    conn.close()
    return trade


def get_trade(trade_id: int, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    owns_conn = conn is None
    conn = conn or connect_trades()
    row = conn.execute("SELECT * FROM trades WHERE id = ?", (trade_id,)).fetchone()
    if owns_conn:
        conn.close()
    if row is None:
        raise RuntimeError("Trade introuvable.")
    return dict(row)


def build_daily_trade_report() -> dict[str, Any]:
    trades = list_trades("active")
    analyses = [analyze_trade(trade) for trade in trades]
    subject = f"Suivi swing trades - {date.today().isoformat()}"
    lines = [
        subject,
        "",
        f"Trades actifs: {len(analyses)}",
        "",
    ]
    if not analyses:
        lines.append("Aucun trade actif a suivre.")
    for item in analyses:
        lines.extend(format_trade_analysis(item))
        lines.append("")
    return {"subject": subject, "body": "\n".join(lines), "analyses": analyses}


def send_daily_trade_report(to_email: str | None = None) -> dict[str, Any]:
    report = build_daily_trade_report()
    recipient = to_email or os.environ.get("ALERT_EMAIL") or DEFAULT_ALERT_EMAIL
    send_email(recipient, report["subject"], report["body"])
    return {**report, "sent_to": recipient}


def analyze_trade(trade: dict[str, Any]) -> dict[str, Any]:
    current_price = latest_close(trade["ticker"])
    entry = float(trade["entry_price"])
    target = float(trade["target_price"])
    stop = float(trade["stop_price"])
    side = str(trade["side"]).upper()

    if side == "LONG":
        pnl_pct = (current_price / entry - 1.0) * 100.0
        target_gap_pct = (target / current_price - 1.0) * 100.0
        stop_gap_pct = (current_price / stop - 1.0) * 100.0 if stop > 0 else None
        alert = "Objectif touche ou depasse." if current_price >= target else ("Stop/invalidation touche." if current_price <= stop else "Trade actif.")
    else:
        pnl_pct = (entry / current_price - 1.0) * 100.0 if current_price > 0 else 0.0
        target_gap_pct = (current_price / target - 1.0) * 100.0 if target > 0 else None
        stop_gap_pct = (stop / current_price - 1.0) * 100.0 if current_price > 0 else None
        alert = "Objectif de couverture touche ou depasse." if current_price <= target else ("Stop/invalidation touche." if current_price >= stop else "Trade actif.")

    return {
        **trade,
        "current_price": round(current_price, 2),
        "pnl_pct": round(pnl_pct, 2),
        "target_gap_pct": round(target_gap_pct, 2) if target_gap_pct is not None else None,
        "stop_gap_pct": round(stop_gap_pct, 2) if stop_gap_pct is not None else None,
        "alert": alert,
        "checked_at": datetime.utcnow().isoformat(timespec="seconds"),
    }


def latest_close(ticker: str) -> float:
    end = pd.Timestamp(date.today()) + pd.DateOffset(days=1)
    start = end - pd.DateOffset(days=14)
    prices = download_prices(ticker, start, end)
    return float(prices["Close"].dropna().iloc[-1])


def send_email(to_email: str, subject: str, body: str) -> None:
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = os.environ.get("SMTP_USER")
    password = os.environ.get("SMTP_PASSWORD")
    from_email = os.environ.get("SMTP_FROM") or user
    if not user or not password or not from_email:
        raise RuntimeError("Configuration email manquante: SMTP_USER, SMTP_PASSWORD et SMTP_FROM requis.")

    message = EmailMessage()
    message["From"] = from_email
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content(body)

    with smtplib.SMTP(host, port, timeout=30) as smtp:
        smtp.starttls()
        smtp.login(user, password)
        smtp.send_message(message)


def format_trade_analysis(item: dict[str, Any]) -> list[str]:
    return [
        f"{item['ticker']} {item['side']} | trade #{item['id']}",
        f"Entree: {item['entry_date']} a {float(item['entry_price']):.2f}",
        f"Prix actuel: {item['current_price']:.2f} | P/L: {item['pnl_pct']:.2f}%",
        f"Objectif: {float(item['target_price']):.2f} | distance objectif: {format_pct(item.get('target_gap_pct'))}",
        f"Stop: {float(item['stop_price']):.2f} | marge stop: {format_pct(item.get('stop_gap_pct'))}",
        f"Sortie prevue: {item['exit_date']}",
        f"Lecture: {item['alert']}",
        f"These: {item.get('thesis') or '-'}",
    ]


def format_pct(value: Any) -> str:
    if value is None:
        return "-"
    return f"{float(value):.2f}%"


def nullable_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    return float(value)

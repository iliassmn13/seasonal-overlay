from __future__ import annotations

import csv
import io
import json
import sqlite3
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional

import yfinance as yf


DB_PATH = Path("data/stocks.sqlite")
NASDAQ_LISTED_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt"
OTHER_LISTED_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"
NASDAQ_SCREENER_URL = "https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit=25&download=true"

SEED_STOCKS = [
    ("AAPL", "Apple Inc.", "NASDAQ", "Technology", "Consumer Electronics"),
    ("MSFT", "Microsoft Corporation", "NASDAQ", "Technology", "Software - Infrastructure"),
    ("NVDA", "NVIDIA Corporation", "NASDAQ", "Technology", "Semiconductors"),
    ("TSLA", "Tesla, Inc.", "NASDAQ", "Consumer Cyclical", "Auto Manufacturers"),
    ("AMZN", "Amazon.com, Inc.", "NASDAQ", "Consumer Cyclical", "Internet Retail"),
    ("GOOGL", "Alphabet Inc.", "NASDAQ", "Communication Services", "Internet Content & Information"),
    ("META", "Meta Platforms, Inc.", "NASDAQ", "Communication Services", "Internet Content & Information"),
    ("JPM", "JPMorgan Chase & Co.", "NYSE", "Financial Services", "Banks - Diversified"),
    ("XOM", "Exxon Mobil Corporation", "NYSE", "Energy", "Oil & Gas Integrated"),
    ("SPY", "SPDR S&P 500 ETF Trust", "NYSE ARCA", "ETF", "Large Blend"),
]


@dataclass(frozen=True)
class Stock:
    symbol: str
    name: str
    exchange: str
    sector: str
    industry: str


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    ensure_schema(conn)
    return conn


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS stocks (
            symbol TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            exchange TEXT NOT NULL DEFAULT '',
            sector TEXT NOT NULL DEFAULT '',
            industry TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_stocks_name ON stocks(name)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_stocks_sector ON stocks(sector)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_stocks_industry ON stocks(industry)")
    conn.commit()


def seed_if_empty(conn: sqlite3.Connection) -> None:
    count = conn.execute("SELECT COUNT(*) FROM stocks").fetchone()[0]
    if count:
        return
    upsert_stocks(conn, [Stock(*row) for row in SEED_STOCKS])


def refresh_us_listings(conn: sqlite3.Connection) -> int:
    stocks = list(fetch_nasdaq_listed()) + list(fetch_other_listed()) + list(fetch_nasdaq_screener())
    upsert_stocks(conn, stocks)
    return len(stocks)


def fetch_text(url: str) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/json,text/plain,*/*",
            "Origin": "https://www.nasdaq.com",
            "Referer": "https://www.nasdaq.com/",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", errors="replace")


def fetch_nasdaq_listed() -> Iterable[Stock]:
    text = fetch_text(NASDAQ_LISTED_URL)
    reader = csv.DictReader(io.StringIO(text), delimiter="|")
    for row in reader:
        symbol = clean_symbol(row.get("Symbol", ""))
        name = clean_name(row.get("Security Name", ""))
        if is_valid_symbol(symbol) and row.get("Test Issue", "N") != "Y":
            yield Stock(symbol, name, "NASDAQ", "", "")


def fetch_other_listed() -> Iterable[Stock]:
    text = fetch_text(OTHER_LISTED_URL)
    reader = csv.DictReader(io.StringIO(text), delimiter="|")
    for row in reader:
        symbol = clean_symbol(row.get("ACT Symbol", ""))
        name = clean_name(row.get("Security Name", ""))
        exchange = row.get("Exchange", "") or ""
        if is_valid_symbol(symbol) and row.get("Test Issue", "N") != "Y":
            yield Stock(symbol, name, exchange, "", "")


def fetch_nasdaq_screener() -> Iterable[Stock]:
    payload = json.loads(fetch_text(NASDAQ_SCREENER_URL))
    rows = payload.get("data", {}).get("rows", [])
    for row in rows:
        symbol = clean_symbol(row.get("symbol", ""))
        name = clean_name(row.get("name", ""))
        sector = clean_name(row.get("sector", ""))
        industry = clean_name(row.get("industry", ""))
        if is_valid_symbol(symbol):
            yield Stock(symbol, name, "US", sector, industry)


def clean_symbol(symbol: str) -> str:
    return symbol.strip().replace("$", "-").replace(".", "-").upper()


def clean_name(name: str) -> str:
    return name.strip()


def is_valid_symbol(symbol: str) -> bool:
    if not symbol or "File" in symbol:
        return False
    return not any(part in symbol for part in ("^", "/"))


def upsert_stocks(conn: sqlite3.Connection, stocks: Iterable[Stock]) -> None:
    conn.executemany(
        """
        INSERT INTO stocks(symbol, name, exchange, sector, industry, updated_at)
        VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(symbol) DO UPDATE SET
            name = excluded.name,
            exchange = excluded.exchange,
            sector = CASE
                WHEN excluded.sector != '' AND stocks.sector = '' THEN excluded.sector
                ELSE stocks.sector
            END,
            industry = CASE
                WHEN excluded.industry != '' AND stocks.industry = '' THEN excluded.industry
                ELSE stocks.industry
            END,
            updated_at = CURRENT_TIMESTAMP
        """,
        [(stock.symbol, stock.name, stock.exchange, stock.sector, stock.industry) for stock in stocks],
    )
    conn.commit()


def search_stocks(
    conn: sqlite3.Connection,
    query: str = "",
    sector: str = "",
    industry: str = "",
    limit: int = 80,
) -> List[Stock]:
    clauses = []
    values: List[str] = []
    if query:
        clauses.append("(symbol LIKE ? OR name LIKE ?)")
        like = f"%{query.upper()}%"
        values.extend([like, f"%{query}%"])
    if sector:
        clauses.append("sector = ?")
        values.append(sector)
    if industry:
        clauses.append("industry = ?")
        values.append(industry)

    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    rows = conn.execute(
        f"""
        SELECT symbol, name, exchange, sector, industry
        FROM stocks
        {where}
        ORDER BY
            CASE WHEN sector = '' THEN 1 ELSE 0 END,
            symbol
        LIMIT ?
        """,
        values + [str(limit)],
    ).fetchall()
    return [Stock(**dict(row)) for row in rows]


def get_stock(conn: sqlite3.Connection, symbol: str) -> Optional[Stock]:
    row = conn.execute(
        "SELECT symbol, name, exchange, sector, industry FROM stocks WHERE symbol = ?",
        (clean_symbol(symbol),),
    ).fetchone()
    return Stock(**dict(row)) if row else None


def get_facets(conn: sqlite3.Connection) -> dict:
    sectors = [
        row[0]
        for row in conn.execute(
            "SELECT DISTINCT sector FROM stocks WHERE sector != '' ORDER BY sector"
        ).fetchall()
    ]
    industries = [
        row[0]
        for row in conn.execute(
            "SELECT DISTINCT industry FROM stocks WHERE industry != '' ORDER BY industry"
        ).fetchall()
    ]
    total = conn.execute("SELECT COUNT(*) FROM stocks").fetchone()[0]
    enriched = conn.execute("SELECT COUNT(*) FROM stocks WHERE sector != '' OR industry != ''").fetchone()[0]
    return {"sectors": sectors, "industries": industries, "total": total, "enriched": enriched}


def enrich_stock(conn: sqlite3.Connection, symbol: str) -> Stock:
    symbol = clean_symbol(symbol)
    current = get_stock(conn, symbol)
    try:
        info = yf.Ticker(symbol).get_info()
    except Exception:
        info = {}

    name = info.get("longName") or info.get("shortName") or (current.name if current else symbol)
    exchange = info.get("exchange") or info.get("fullExchangeName") or (current.exchange if current else "")
    sector = info.get("sector") or (current.sector if current else "")
    industry = info.get("industry") or (current.industry if current else "")

    stock = Stock(symbol, name, exchange, sector, industry)
    upsert_stocks(conn, [stock])
    return stock

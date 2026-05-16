from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import pandas as pd

from seasonal_overlay import download_prices


SECTOR_ETFS = {
    "Basic Materials": "XLB",
    "Communication Services": "XLC",
    "Consumer Cyclical": "XLY",
    "Consumer Defensive": "XLP",
    "Consumer Discretionary": "XLY",
    "Consumer Staples": "XLP",
    "Energy": "XLE",
    "Financial Services": "XLF",
    "Financial": "XLF",
    "Healthcare": "XLV",
    "Health Care": "XLV",
    "Industrials": "XLI",
    "Real Estate": "XLRE",
    "Technology": "XLK",
    "Utilities": "XLU",
}


@dataclass(frozen=True)
class MarketSnapshot:
    symbol: str
    name: str
    last_close: float
    return_5d: float
    return_20d: float
    return_60d: float
    above_20d: bool
    above_50d: bool
    above_200d: bool
    trend: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "name": self.name,
            "last_close": round(self.last_close, 2),
            "return_5d": round(self.return_5d, 2),
            "return_20d": round(self.return_20d, 2),
            "return_60d": round(self.return_60d, 2),
            "above_20d": self.above_20d,
            "above_50d": self.above_50d,
            "above_200d": self.above_200d,
            "trend": self.trend,
        }


def run_market_agent(
    ticker: str,
    stock: dict[str, Any],
    signals: list[dict[str, Any]],
) -> dict[str, Any]:
    ticker = ticker.upper()
    sector = str(stock.get("sector") or "")
    sector_etf = SECTOR_ETFS.get(sector)

    symbols = {
        ticker: stock.get("name") or ticker,
        "SPY": "S&P 500",
        "QQQ": "Nasdaq 100",
        "IWM": "Russell 2000",
        "^VIX": "VIX",
    }
    if sector_etf:
        symbols[sector_etf] = f"ETF secteur {sector}"

    snapshots: dict[str, MarketSnapshot] = {}
    errors: list[str] = []
    end = pd.Timestamp(date.today()) + pd.DateOffset(days=1)
    start = end - pd.DateOffset(days=330)

    for symbol, name in symbols.items():
        try:
            prices = download_prices(symbol, start, end)
            snapshots[symbol] = build_snapshot(symbol, name, prices)
        except Exception as exc:
            errors.append(f"{symbol}: {exc}")

    if ticker not in snapshots:
        raise RuntimeError("Impossible d'analyser le titre: donnees de prix indisponibles.")

    conclusion = build_agent_conclusion(
        ticker=ticker,
        sector=sector,
        sector_etf=sector_etf,
        snapshots=snapshots,
        signals=signals,
    )

    return {
        "ticker": ticker,
        "as_of": date.today().isoformat(),
        "sector": sector,
        "sector_etf": sector_etf,
        "conclusion": conclusion,
        "snapshots": [snapshot.as_dict() for snapshot in snapshots.values()],
        "errors": errors,
        "disclaimer": (
            "Analyse statistique et contextuelle, pas un conseil financier. "
            "Toujours verifier tendance, news, earnings, liquidite et risque."
        ),
    }


def build_snapshot(symbol: str, name: str, prices: pd.DataFrame) -> MarketSnapshot:
    close = prices["Close"].dropna()
    if len(close) < 60:
        raise RuntimeError("pas assez d'historique recent")

    last = float(close.iloc[-1])
    ma20 = float(close.rolling(20).mean().iloc[-1])
    ma50 = float(close.rolling(50).mean().iloc[-1])
    ma200 = float(close.rolling(200).mean().iloc[-1]) if len(close) >= 200 else ma50

    above_20d = last > ma20
    above_50d = last > ma50
    above_200d = last > ma200
    if above_20d and above_50d and above_200d:
        trend = "haussiere"
    elif not above_20d and not above_50d:
        trend = "baissiere"
    else:
        trend = "mixte"

    return MarketSnapshot(
        symbol=symbol,
        name=name,
        last_close=last,
        return_5d=period_return(close, 5),
        return_20d=period_return(close, 20),
        return_60d=period_return(close, 60),
        above_20d=above_20d,
        above_50d=above_50d,
        above_200d=above_200d,
        trend=trend,
    )


def period_return(close: pd.Series, days: int) -> float:
    if len(close) <= days:
        return 0.0
    return float((close.iloc[-1] / close.iloc[-days - 1] - 1.0) * 100.0)


def build_agent_conclusion(
    ticker: str,
    sector: str,
    sector_etf: str | None,
    snapshots: dict[str, MarketSnapshot],
    signals: list[dict[str, Any]],
) -> dict[str, Any]:
    stock = snapshots[ticker]
    spy = snapshots.get("SPY")
    qqq = snapshots.get("QQQ")
    iwm = snapshots.get("IWM")
    vix = snapshots.get("^VIX")
    sector_snapshot = snapshots.get(sector_etf) if sector_etf else None

    market_score = 0
    reasons: list[str] = []
    warnings: list[str] = []

    for snapshot in [spy, qqq, iwm]:
        if snapshot is None:
            continue
        if snapshot.trend == "haussiere":
            market_score += 1
        elif snapshot.trend == "baissiere":
            market_score -= 1

    if stock.trend == "haussiere":
        market_score += 2
        reasons.append(f"{ticker} est au-dessus de ses moyennes 20/50/200 jours.")
    elif stock.trend == "baissiere":
        market_score -= 2
        warnings.append(f"{ticker} est sous ses moyennes courtes, contexte plus fragile.")
    else:
        warnings.append(f"{ticker} a une tendance mixte, donc les signaux demandent confirmation.")

    if sector_snapshot:
        if sector_snapshot.trend == "haussiere":
            market_score += 1
            reasons.append(f"Le secteur {sector} via {sector_etf} confirme une tendance haussiere.")
        elif sector_snapshot.trend == "baissiere":
            market_score -= 1
            warnings.append(f"Le secteur {sector} via {sector_etf} est faible.")

    if spy and spy.trend == "haussiere":
        reasons.append("SPY confirme un regime de marche favorable au risque.")
    elif spy and spy.trend == "baissiere":
        warnings.append("SPY est en tendance baissiere: les achats saisonniers sont moins robustes.")

    vix_level = vix.last_close if vix else None
    if vix_level is not None:
        if vix_level < 18:
            market_score += 1
            reasons.append(f"VIX bas/modere ({vix_level:.2f}), volatilite contenue.")
        elif vix_level > 25:
            market_score -= 2
            warnings.append(f"VIX eleve ({vix_level:.2f}), risque de faux signaux.")
        else:
            warnings.append(f"VIX intermediaire ({vix_level:.2f}), prudence sur la taille de position.")

    signal_reviews = review_signals(signals, market_score, stock)
    if market_score >= 4:
        verdict = "valid"
        title = "Agent: entrees validees avec contexte favorable"
        summary = "Le marche, le titre et le risque de volatilite soutiennent les signaux saisonniers."
    elif market_score >= 1:
        verdict = "caution"
        title = "Agent: entrees valides mais prudentes"
        summary = "Les signaux saisonniers restent exploitables, mais le contexte marche n'est pas parfaitement aligne."
    else:
        verdict = "invalid"
        title = "Agent: entrees non validees pour l'instant"
        summary = "Le contexte de marche actuel contredit ou affaiblit trop les signaux saisonniers."

    return {
        "verdict": verdict,
        "title": title,
        "summary": summary,
        "market_score": market_score,
        "reasons": reasons,
        "warnings": warnings,
        "signal_reviews": signal_reviews,
    }


def review_signals(signals: list[dict[str, Any]], market_score: int, stock: MarketSnapshot) -> list[dict[str, str]]:
    reviews: list[dict[str, str]] = []
    for signal in signals:
        side = str(signal.get("side", "")).upper()
        expected = float(signal.get("expected_return_pct") or 0)
        win_rate = float(signal.get("historical_win_rate_pct") or 0)
        window = f"{signal.get('entry_month_day')} -> {signal.get('exit_month_day')}"

        if side == "LONG":
            if market_score >= 1 and stock.trend != "baissiere":
                status = "valide"
                note = "Le contexte actuel soutient l'achat saisonnier."
            elif market_score >= 1:
                status = "prudent"
                note = "Le marche aide, mais le titre manque de tendance propre."
            else:
                status = "non valide"
                note = "Le contexte actuel ne confirme pas assez l'achat."
        else:
            if market_score <= -1 or stock.trend == "baissiere":
                status = "valide"
                note = "La faiblesse du contexte soutient mieux le short."
            elif market_score <= 1:
                status = "prudent"
                note = "Le short peut se travailler seulement avec confirmation prix."
            else:
                status = "non valide"
                note = "Le marche est trop favorable au risque pour valider le short."

        reviews.append(
            {
                "side": side,
                "window": window,
                "status": status,
                "note": note,
                "stats": f"Historique: {expected:.2f}% moyen, reussite {win_rate:.1f}%.",
            }
        )
    return reviews

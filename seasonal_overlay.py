#!/usr/bin/env python3
"""
Superpose les performances saisonnieres d'une action sur le mois courant et le
mois suivant, puis propose des fenetres long/short basees sur les 10 dernieres
annees.

Usage:
    python seasonal_overlay.py AAPL
    python seasonal_overlay.py TSLA --as-of 2025-05-16 --years 10
"""

from __future__ import annotations

import argparse
import calendar
import math
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Dict, Iterable, Optional, Tuple

import pandas as pd
import plotly.graph_objects as go
import yfinance as yf


PREDICTION_MODELS = {
    "seasonal": "Saisonnalite",
    "similarity": "Annee similaire",
    "market_residual": "Residuel marche",
    "ml_classic": "ML classique",
    "ensemble": "Ensemble",
}


@dataclass(frozen=True)
class SignalWindow:
    side: str
    entry_day: int
    exit_day: int
    entry_label: str
    exit_label: str
    expected_return_pct: float
    win_rate_pct: float
    sample_years: int
    max_drawdown_pct: float


@dataclass(frozen=True)
class AnalysisResult:
    ticker: str
    as_of: date
    path_frame: pd.DataFrame
    calendar_frame: pd.DataFrame
    signal_frame: pd.DataFrame
    trade_plans: list[dict[str, object]]
    figure: go.Figure


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Superpose le mois courant + le mois suivant d'une action sur les "
            "10 dernieres annees et propose des points d'entree/sortie."
        )
    )
    parser.add_argument("ticker", help="Symbole boursier, ex: AAPL, MSFT, SPY, TSLA")
    parser.add_argument("--years", type=int, default=10, help="Nombre d'annees a comparer")
    parser.add_argument(
        "--as-of",
        type=str,
        default=None,
        help="Date de debut YYYY-MM-DD. Par defaut: aujourd'hui.",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        default=None,
        help="Date de fin YYYY-MM-DD. Par defaut: deux mois apres la date de debut.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("output"),
        help="Dossier ou ecrire le graphique HTML et les CSV.",
    )
    parser.add_argument(
        "--min-window",
        type=int,
        default=5,
        help="Duree minimale d'une fenetre de trade, en jours de bourse.",
    )
    parser.add_argument(
        "--max-window",
        type=int,
        default=30,
        help="Duree maximale d'une fenetre de trade, en jours de bourse.",
    )
    parser.add_argument(
        "--exclude-years",
        type=str,
        default="",
        help="Annees a exclure de l'analyse, separees par des virgules. Ex: 2020,2022",
    )
    return parser.parse_args()


def parse_as_of(value: Optional[str]) -> date:
    if value is None:
        return date.today()
    return datetime.strptime(value, "%Y-%m-%d").date()


def default_end_date(start: date) -> date:
    return (pd.Timestamp(start) + pd.DateOffset(months=2)).date()


def parse_end_date(value: Optional[str], start: date) -> date:
    if not value:
        return default_end_date(start)
    end = datetime.strptime(value, "%Y-%m-%d").date()
    if end <= start:
        raise ValueError("La date de fin doit etre apres la date de debut.")
    return end


def parse_excluded_years(value: object) -> set[int]:
    if value is None:
        return set()
    if isinstance(value, str):
        raw_values = [part.strip() for part in value.split(",")]
    elif isinstance(value, (list, tuple, set)):
        raw_values = list(value)
    else:
        raw_values = [value]

    years: set[int] = set()
    for raw in raw_values:
        if raw in (None, ""):
            continue
        year = int(raw)
        if year < 1900 or year > 2100:
            raise ValueError(f"Annee exclue invalide: {year}")
        years.add(year)
    return years


def parse_prediction_models(value: object) -> list[str]:
    if value is None:
        return ["seasonal"]
    if isinstance(value, str):
        raw_values = [part.strip() for part in value.split(",")]
    elif isinstance(value, (list, tuple, set)):
        raw_values = list(value)
    else:
        raw_values = [value]
    models = [str(item).strip() for item in raw_values if str(item).strip()]
    models = [model for model in models if model in PREDICTION_MODELS]
    return models or ["seasonal"]


def month_window(year: int, month: int) -> Tuple[pd.Timestamp, pd.Timestamp]:
    start = pd.Timestamp(year=year, month=month, day=1)
    end = start + pd.DateOffset(months=2)
    return start, end


def seasonal_window_for_year(
    reference: date,
    year: int,
    end_reference: Optional[date] = None,
) -> Tuple[pd.Timestamp, pd.Timestamp]:
    day = min(reference.day, calendar.monthrange(year, reference.month)[1])
    start = pd.Timestamp(year=year, month=reference.month, day=day)
    if end_reference is None:
        end = start + pd.DateOffset(months=2)
    else:
        end_year = year + (1 if (end_reference.month, end_reference.day) <= (reference.month, reference.day) else 0)
        end_day = min(end_reference.day, calendar.monthrange(end_year, end_reference.month)[1])
        end = pd.Timestamp(year=end_year, month=end_reference.month, day=end_day)
    return start, end


def chart_axis_dates(as_of: date, length: int) -> pd.DatetimeIndex:
    if length <= 0:
        return pd.DatetimeIndex([])
    start = pd.Timestamp(as_of)
    if length == 1:
        return pd.DatetimeIndex([start])
    rest = pd.bdate_range(start + pd.offsets.BDay(1), periods=length - 1)
    return pd.DatetimeIndex([start, *rest])


def download_prices(ticker: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    data = yf.download(
        ticker,
        start=start.strftime("%Y-%m-%d"),
        end=end.strftime("%Y-%m-%d"),
        auto_adjust=True,
        progress=False,
        threads=False,
    )
    if data.empty:
        raise RuntimeError(f"Aucune donnee trouvee pour {ticker}.")

    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)

    required = {"Open", "High", "Low", "Close", "Volume"}
    missing = required.difference(data.columns)
    if missing:
        raise RuntimeError(f"Colonnes manquantes dans les donnees: {sorted(missing)}")

    return data.loc[:, ["Open", "High", "Low", "Close", "Volume"]].dropna()


def build_seasonal_paths(
    prices: pd.DataFrame,
    as_of: date,
    years: int,
    excluded_years: Optional[set[int]] = None,
    end_date: Optional[date] = None,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    paths: list[pd.Series] = []
    calendar_rows: list[pd.DataFrame] = []
    excluded_years = excluded_years or set()

    for year in range(as_of.year, as_of.year - years, -1):
        if year in excluded_years:
            continue
        start, end = seasonal_window_for_year(as_of, year, end_date)
        chunk = prices.loc[(prices.index >= start) & (prices.index < end)].copy()
        if len(chunk) < 5:
            continue

        normalized = (chunk["Close"] / chunk["Close"].iloc[0] - 1.0) * 100.0
        normalized.index = range(len(normalized))
        normalized.name = str(year)
        paths.append(normalized)

        year_calendar = pd.DataFrame(
            {
                "year": year,
                "day": range(len(chunk)),
                "date": chunk.index.strftime("%Y-%m-%d"),
                "close": chunk["Close"].to_numpy(),
                "return_pct": normalized.to_numpy(),
            }
        )
        calendar_rows.append(year_calendar)

    if not paths:
        raise RuntimeError("Pas assez de donnees pour construire les courbes saisonnieres.")

    path_frame = pd.concat(paths, axis=1)
    calendar_frame = pd.concat(calendar_rows, ignore_index=True)
    return path_frame, calendar_frame


def max_drawdown(series: pd.Series) -> float:
    running_max = series.cummax()
    drawdown = series - running_max
    return float(drawdown.min())


def score_windows(
    path_frame: pd.DataFrame,
    calendar_frame: pd.DataFrame,
    min_window: int,
    max_window: int,
) -> Tuple[SignalWindow, SignalWindow]:
    mean_curve = path_frame.mean(axis=1, skipna=True).dropna()
    available_days = len(mean_curve)
    max_window = min(max_window, max(min_window, available_days - 1))
    min_samples = max(3, math.ceil(path_frame.shape[1] * 0.7))

    best_long: Optional[Dict[str, float]] = None
    best_short: Optional[Dict[str, float]] = None

    for entry in range(0, available_days - min_window):
        latest_exit = min(available_days - 1, entry + max_window)
        for exit_ in range(entry + min_window, latest_exit + 1):
            returns = path_frame.iloc[exit_] - path_frame.iloc[entry]
            returns = returns.dropna()
            if len(returns) < min_samples:
                continue

            long_return = float(returns.mean())
            short_return = -long_return
            long_win_rate = float((returns > 0).mean() * 100.0)
            short_win_rate = float((returns < 0).mean() * 100.0)
            risk = abs(max_drawdown(mean_curve.iloc[entry : exit_ + 1]))

            long_score = long_return * (long_win_rate / 100.0) - 0.25 * risk
            short_score = short_return * (short_win_rate / 100.0) - 0.25 * risk

            if best_long is None or long_score > best_long["score"]:
                best_long = {
                    "score": long_score,
                    "entry": float(entry),
                    "exit": float(exit_),
                    "expected": long_return,
                    "win_rate": long_win_rate,
                    "sample_years": float(len(returns)),
                    "risk": risk,
                }
            if best_short is None or short_score > best_short["score"]:
                best_short = {
                    "score": short_score,
                    "entry": float(entry),
                    "exit": float(exit_),
                    "expected": short_return,
                    "win_rate": short_win_rate,
                    "sample_years": float(len(returns)),
                    "risk": risk,
                }

    if best_long is None or best_short is None:
        raise RuntimeError("Impossible de scorer les fenetres: pas assez de donnees.")

    return (
        to_signal("LONG", best_long, calendar_frame),
        to_signal("SHORT", best_short, calendar_frame),
    )


def label_for_day(calendar_frame: pd.DataFrame, day: int) -> str:
    rows = calendar_frame.loc[calendar_frame["day"] == day, "date"]
    if rows.empty:
        return f"jour {day}"
    month_days = pd.to_datetime(rows).dt.strftime("%m-%d")
    return str(month_days.mode().iloc[0])


def to_signal(
    side: str,
    raw: Dict[str, float],
    calendar_frame: pd.DataFrame,
) -> SignalWindow:
    entry_day = int(raw["entry"])
    exit_day = int(raw["exit"])
    return SignalWindow(
        side=side,
        entry_day=entry_day,
        exit_day=exit_day,
        entry_label=label_for_day(calendar_frame, entry_day),
        exit_label=label_for_day(calendar_frame, exit_day),
        expected_return_pct=float(raw["expected"]),
        win_rate_pct=float(raw["win_rate"]),
        sample_years=int(raw["sample_years"]),
        max_drawdown_pct=float(raw["risk"]),
    )


def make_signal_frame(signals: Iterable[SignalWindow]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "side": signal.side,
                "entry_day": signal.entry_day,
                "exit_day": signal.exit_day,
                "entry_month_day": signal.entry_label,
                "exit_month_day": signal.exit_label,
                "expected_return_pct": round(signal.expected_return_pct, 2),
                "historical_win_rate_pct": round(signal.win_rate_pct, 1),
                "sample_years": signal.sample_years,
                "seasonal_max_drawdown_pct": round(signal.max_drawdown_pct, 2),
            }
            for signal in signals
        ]
    )


def build_trade_plans(
    prices: pd.DataFrame,
    signals: Iterable[SignalWindow],
    as_of: date,
    path_length: int,
) -> list[dict[str, object]]:
    current_prices = prices.loc[prices.index <= pd.Timestamp(as_of)].copy()
    if current_prices.empty:
        current_prices = prices.copy()
    recent = current_prices.tail(160)
    current_close = float(current_prices.iloc[-1]["Close"])
    atr = average_true_range(recent)
    levels = support_resistance_levels(recent, current_close)
    x_dates = chart_axis_dates(as_of, path_length)

    plans: list[dict[str, object]] = []
    for signal in signals:
        entry_date = x_dates[signal.entry_day] if signal.entry_day < len(x_dates) else x_dates[-1]
        exit_date = x_dates[signal.exit_day] if signal.exit_day < len(x_dates) else x_dates[-1]
        expected = signal.expected_return_pct / 100.0
        if signal.side == "LONG":
            support = levels["support_1"] or current_close
            support_2 = levels["support_2"] or support
            resistance = levels["resistance_1"] or current_close * (1 + max(expected, 0.03))
            ideal_entry = choose_long_entry(current_close, support, resistance, atr)
            zone_low = min(ideal_entry, support)
            zone_high = max(ideal_entry, min(current_close, ideal_entry + atr * 0.6))
            stop = min(support_2, support - atr)
            target_seasonal = ideal_entry * (1 + max(expected, 0.01))
            target = max(target_seasonal, resistance)
            potential = (target / ideal_entry - 1.0) * 100.0
            risk = (ideal_entry / stop - 1.0) * 100.0 if stop > 0 else None
            thesis = "Acheter pres du support ou sur cassure confirmee, puis viser la resistance/objectif saisonnier."
        else:
            resistance = levels["resistance_1"] or current_close
            resistance_2 = levels["resistance_2"] or resistance
            support = levels["support_1"] or current_close * (1 - max(expected, 0.03))
            ideal_entry = choose_short_entry(current_close, support, resistance, atr)
            zone_low = min(ideal_entry, max(current_close, ideal_entry - atr * 0.6))
            zone_high = max(ideal_entry, resistance)
            stop = max(resistance_2, resistance + atr)
            target_seasonal = ideal_entry * (1 - max(expected, 0.01))
            target = min(target_seasonal, support)
            potential = (ideal_entry / target - 1.0) * 100.0 if target > 0 else None
            risk = (stop / ideal_entry - 1.0) * 100.0 if ideal_entry > 0 else None
            thesis = "Shorter pres de la resistance ou apres rejet, puis viser le support/objectif saisonnier."

        plans.append(
            {
                "side": signal.side,
                "entry_date": entry_date.strftime("%Y-%m-%d"),
                "exit_date": exit_date.strftime("%Y-%m-%d"),
                "entry_month_day": signal.entry_label,
                "exit_month_day": signal.exit_label,
                "current_close": round(current_close, 2),
                "ideal_entry": round(ideal_entry, 2),
                "entry_zone_low": round(zone_low, 2),
                "entry_zone_high": round(zone_high, 2),
                "optimal_exit": round(target, 2),
                "stop_price": round(stop, 2),
                "potential_gain_pct": round(potential, 2) if potential is not None else None,
                "risk_pct": round(risk, 2) if risk is not None else None,
                "support_1": round(levels["support_1"], 2) if levels["support_1"] else None,
                "support_2": round(levels["support_2"], 2) if levels["support_2"] else None,
                "resistance_1": round(levels["resistance_1"], 2) if levels["resistance_1"] else None,
                "resistance_2": round(levels["resistance_2"], 2) if levels["resistance_2"] else None,
                "atr_14": round(atr, 2),
                "expected_return_pct": round(signal.expected_return_pct, 2),
                "win_rate_pct": round(signal.win_rate_pct, 1),
                "thesis": thesis,
            }
        )
    return plans


def average_true_range(prices: pd.DataFrame, period: int = 14) -> float:
    if prices.empty:
        return 0.0
    high_low = prices["High"] - prices["Low"]
    high_close = (prices["High"] - prices["Close"].shift()).abs()
    low_close = (prices["Low"] - prices["Close"].shift()).abs()
    true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr = true_range.rolling(period).mean().dropna()
    if atr.empty:
        return float(true_range.mean() or 0.0)
    return float(atr.iloc[-1])


def support_resistance_levels(prices: pd.DataFrame, current_close: float) -> dict[str, float | None]:
    if prices.empty:
        return {"support_1": None, "support_2": None, "resistance_1": None, "resistance_2": None}

    lows = prices["Low"].dropna()
    highs = prices["High"].dropna()
    pivot_lows = lows[(lows.shift(2) > lows) & (lows.shift(1) > lows) & (lows.shift(-1) > lows) & (lows.shift(-2) > lows)]
    pivot_highs = highs[(highs.shift(2) < highs) & (highs.shift(1) < highs) & (highs.shift(-1) < highs) & (highs.shift(-2) < highs)]

    support_candidates = pivot_lows[pivot_lows <= current_close].tolist()
    resistance_candidates = pivot_highs[pivot_highs >= current_close].tolist()
    if not support_candidates:
        support_candidates = lows[lows <= current_close].tail(60).tolist()
    if not resistance_candidates:
        resistance_candidates = highs[highs >= current_close].tail(60).tolist()

    supports = sorted(set(round(float(value), 2) for value in support_candidates), reverse=True)
    resistances = sorted(set(round(float(value), 2) for value in resistance_candidates))
    return {
        "support_1": supports[0] if len(supports) > 0 else None,
        "support_2": supports[1] if len(supports) > 1 else (supports[0] if supports else None),
        "resistance_1": resistances[0] if len(resistances) > 0 else None,
        "resistance_2": resistances[1] if len(resistances) > 1 else (resistances[0] if resistances else None),
    }


def choose_long_entry(current_close: float, support: float, resistance: float, atr: float) -> float:
    if support > 0 and (current_close - support) / current_close <= 0.04:
        return support + atr * 0.15
    if resistance > current_close and (resistance - current_close) / current_close <= 0.025:
        return resistance + atr * 0.1
    return current_close


def choose_short_entry(current_close: float, support: float, resistance: float, atr: float) -> float:
    if resistance > 0 and (resistance - current_close) / current_close <= 0.04:
        return resistance - atr * 0.15
    if support < current_close and (current_close - support) / current_close <= 0.025:
        return support - atr * 0.1
    return current_close


def add_model_votes(
    signal_frame: pd.DataFrame,
    path_frame: pd.DataFrame,
    market_path_frame: Optional[pd.DataFrame],
    prediction_models: list[str],
) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    use_ensemble = "ensemble" in prediction_models
    active_models = [model for model in prediction_models if model != "ensemble"]
    if use_ensemble and not active_models:
        active_models = ["seasonal", "similarity", "market_residual", "ml_classic"]

    for raw in signal_frame.to_dict(orient="records"):
        votes = evaluate_models_for_signal(raw, path_frame, market_path_frame, active_models)
        valid_votes = sum(1 for vote in votes if vote["vote"] == "valide")
        cautious_votes = sum(1 for vote in votes if vote["vote"] == "prudent")
        total_votes = len(votes)
        model_score = valid_votes + 0.5 * cautious_votes
        if total_votes == 0:
            decision = "non evalue"
        elif model_score >= total_votes * 0.66:
            decision = "valide"
        elif model_score >= total_votes * 0.4:
            decision = "prudent"
        else:
            decision = "rejete"
        rows.append(
            {
                **raw,
                "model_decision": decision,
                "model_score": round(model_score, 1),
                "model_votes": f"{valid_votes}/{total_votes}",
                "model_details": votes,
            }
        )
    return pd.DataFrame(rows)


def evaluate_models_for_signal(
    signal: dict[str, object],
    path_frame: pd.DataFrame,
    market_path_frame: Optional[pd.DataFrame],
    models: list[str],
) -> list[dict[str, object]]:
    votes: list[dict[str, object]] = []
    side = str(signal["side"])
    entry = int(signal["entry_day"])
    exit_ = int(signal["exit_day"])
    seasonal_return = float(signal["expected_return_pct"])
    win_rate = float(signal["historical_win_rate_pct"])

    for model in models:
        if model == "seasonal":
            vote = vote_from_expected(seasonal_return, win_rate)
            votes.append({
                "model": model,
                "label": PREDICTION_MODELS[model],
                "vote": vote,
                "note": f"Rendement moyen {seasonal_return:.2f}%, reussite {win_rate:.1f}%.",
            })
        elif model == "similarity":
            similarity = similarity_vote(path_frame, side, entry, exit_)
            votes.append({"model": model, "label": PREDICTION_MODELS[model], **similarity})
        elif model == "market_residual":
            residual = residual_vote(path_frame, market_path_frame, side, entry, exit_)
            votes.append({"model": model, "label": PREDICTION_MODELS[model], **residual})
        elif model == "ml_classic":
            ml_vote = ml_classic_vote(path_frame, side, entry, exit_)
            votes.append({"model": model, "label": PREDICTION_MODELS[model], **ml_vote})

    return votes


def vote_from_expected(expected_return: float, win_rate: float) -> str:
    if expected_return > 0 and win_rate >= 60:
        return "valide"
    if expected_return > 0 and win_rate >= 50:
        return "prudent"
    return "rejete"


def directional_values(path_frame: pd.DataFrame, side: str, entry: int, exit_: int) -> pd.Series:
    values = (path_frame.iloc[exit_] - path_frame.iloc[entry]).dropna()
    return values if side == "LONG" else -values


def similarity_vote(path_frame: pd.DataFrame, side: str, entry: int, exit_: int) -> dict[str, object]:
    mean_curve = path_frame.mean(axis=1, skipna=True).dropna()
    distances: list[tuple[str, float]] = []
    compare_until = max(3, entry + 1)
    for year in path_frame.columns:
        series = path_frame[year].dropna()
        overlap = min(compare_until, len(series), len(mean_curve))
        if overlap < 3:
            continue
        distance = float(((series.iloc[:overlap] - mean_curve.iloc[:overlap]) ** 2).mean() ** 0.5)
        distances.append((str(year), distance))
    if not distances:
        return {"vote": "prudent", "note": "Similarite insuffisante avant l'entree."}

    closest = [year for year, _ in sorted(distances, key=lambda item: item[1])[:3]]
    returns = directional_values(path_frame[closest], side, entry, exit_)
    average = float(returns.mean()) if len(returns) else 0.0
    win_rate = float((returns > 0).mean() * 100.0) if len(returns) else 0.0
    return {
        "vote": vote_from_expected(average, win_rate),
        "note": f"Annees proches {', '.join(closest)}: moyenne {average:.2f}%, reussite {win_rate:.1f}%.",
    }


def residual_vote(
    path_frame: pd.DataFrame,
    market_path_frame: Optional[pd.DataFrame],
    side: str,
    entry: int,
    exit_: int,
) -> dict[str, object]:
    if market_path_frame is None or market_path_frame.empty:
        return {"vote": "prudent", "note": "SPY indisponible: residuel marche non confirme."}
    common = [year for year in path_frame.columns if year in market_path_frame.columns]
    if len(common) < 3:
        return {"vote": "prudent", "note": "Pas assez d'annees communes avec SPY."}
    stock_returns = (path_frame[common].iloc[exit_] - path_frame[common].iloc[entry]).dropna()
    market_returns = (market_path_frame[common].iloc[exit_] - market_path_frame[common].iloc[entry]).dropna()
    aligned = pd.concat([stock_returns.rename("stock"), market_returns.rename("market")], axis=1).dropna()
    if len(aligned) < 3:
        return {"vote": "prudent", "note": "Residuel marche incomplet."}
    beta = float(aligned["stock"].cov(aligned["market"]) / aligned["market"].var()) if aligned["market"].var() else 1.0
    residual = aligned["stock"] - beta * aligned["market"]
    directional = residual if side == "LONG" else -residual
    average = float(directional.mean())
    win_rate = float((directional > 0).mean() * 100.0)
    return {
        "vote": vote_from_expected(average, win_rate),
        "note": f"Alpha residuel vs SPY {average:.2f}%, beta {beta:.2f}, reussite {win_rate:.1f}%.",
    }


def ml_classic_vote(path_frame: pd.DataFrame, side: str, entry: int, exit_: int) -> dict[str, object]:
    returns = directional_values(path_frame, side, entry, exit_)
    if len(returns) < 4:
        return {"vote": "prudent", "note": "Pas assez d'exemples pour le modele ML simple."}
    feature_rows: list[dict[str, float]] = []
    labels: list[int] = []
    for year in returns.index:
        series = path_frame[year].dropna()
        if len(series) <= exit_:
            continue
        entry_level = float(series.iloc[entry])
        prior_start = max(0, entry - 5)
        prior_momentum = float(series.iloc[entry] - series.iloc[prior_start])
        volatility = float(series.iloc[: entry + 1].diff().std()) if entry > 1 else 0.0
        feature_rows.append({"entry": entry_level, "momentum": prior_momentum, "volatility": volatility})
        labels.append(1 if float(returns.loc[year]) > 0 else 0)
    if len(labels) < 4:
        return {"vote": "prudent", "note": "Features ML insuffisantes."}
    features = pd.DataFrame(feature_rows)
    weights = {
        "momentum": 0.45 if side == "LONG" else -0.45,
        "entry": -0.15 if side == "LONG" else 0.15,
        "volatility": -0.2,
    }
    raw_score = (
        features["momentum"].rank(pct=True).iloc[-1] * weights["momentum"]
        + features["entry"].rank(pct=True).iloc[-1] * weights["entry"]
        + features["volatility"].rank(pct=True).iloc[-1] * weights["volatility"]
    )
    base_probability = sum(labels) / len(labels)
    probability = max(0.0, min(1.0, base_probability + raw_score * 0.25))
    if probability >= 0.6:
        vote = "valide"
    elif probability >= 0.5:
        vote = "prudent"
    else:
        vote = "rejete"
    return {
        "vote": vote,
        "note": f"Probabilite ML simple {probability * 100:.1f}% basee sur momentum, niveau et volatilite.",
    }


def create_chart(
    ticker: str,
    path_frame: pd.DataFrame,
    long_signal: SignalWindow,
    short_signal: SignalWindow,
    as_of: date,
    output_path: Path,
) -> None:
    fig = create_figure(ticker, path_frame, long_signal, short_signal, as_of)
    fig.write_html(output_path, include_plotlyjs="cdn")


def create_figure(
    ticker: str,
    path_frame: pd.DataFrame,
    long_signal: SignalWindow,
    short_signal: SignalWindow,
    as_of: date,
    signal_frame: Optional[pd.DataFrame] = None,
) -> go.Figure:
    fig = go.Figure()
    x_dates = chart_axis_dates(as_of, len(path_frame.index))
    x_labels = x_dates.strftime("%Y-%m-%d")

    for year in path_frame.columns:
        fig.add_trace(
            go.Scatter(
                x=x_dates,
                y=path_frame[year],
                mode="lines",
                name=str(year),
                customdata=path_frame.index,
                opacity=0.45,
                line={"width": 1},
                hovertemplate=(
                    "%{x|%Y-%m-%d}<br>"
                    "Jour de bourse %{customdata}<br>"
                    "%{y:.2f}%<extra>%{fullData.name}</extra>"
                ),
            )
        )

    mean_curve = path_frame.mean(axis=1, skipna=True)
    fig.add_trace(
        go.Scatter(
            x=x_dates,
            y=mean_curve,
            mode="lines",
            name="Moyenne saisonniere",
            customdata=mean_curve.index,
            line={"width": 4, "color": "#111827"},
            hovertemplate=(
                "%{x|%Y-%m-%d}<br>"
                "Jour de bourse %{customdata}<br>"
                "%{y:.2f}%<extra>Moyenne saisonniere</extra>"
            ),
        )
    )

    add_signal_markers(fig, mean_curve, x_dates, long_signal, "#16a34a", signal_frame)
    add_signal_markers(fig, mean_curve, x_dates, short_signal, "#dc2626", signal_frame)
    add_model_overlay_traces(fig, mean_curve, x_dates, signal_frame)

    start_label = x_labels[0]
    end_label = x_labels[-1]
    fig.update_layout(
        title=f"{ticker.upper()} - superposition saisonniere {start_label} -> {end_label}",
        xaxis_title="Date depuis la date de depart choisie",
        yaxis_title="Performance depuis le premier jour (%)",
        template="plotly_white",
        hovermode="x unified",
        legend_title="Annee",
    )
    return fig


def add_model_overlay_traces(
    fig: go.Figure,
    mean_curve: pd.Series,
    x_dates: pd.DatetimeIndex,
    signal_frame: Optional[pd.DataFrame],
) -> None:
    if signal_frame is None or "model_details" not in signal_frame.columns:
        return

    vote_colors = {
        "valide": "#16a34a",
        "prudent": "#d97706",
        "rejete": "#dc2626",
    }
    model_dashes = {
        "seasonal": "solid",
        "similarity": "dash",
        "market_residual": "dot",
        "ml_classic": "dashdot",
    }

    for _, row in signal_frame.iterrows():
        details = row.get("model_details")
        if not isinstance(details, list):
            continue
        entry = int(row["entry_day"])
        exit_ = int(row["exit_day"])
        side = str(row["side"])
        side_offset = 1.15 if side == "LONG" else -1.15

        for index, detail in enumerate(details):
            model = str(detail.get("model", "model"))
            label = str(detail.get("label", model))
            vote = str(detail.get("vote", "prudent"))
            note = str(detail.get("note", ""))
            y_offset = side_offset + (index * 0.38 if side == "LONG" else -index * 0.38)
            x_values = [x_dates[entry], x_dates[exit_]]
            y_values = [mean_curve.iloc[entry] + y_offset, mean_curve.iloc[exit_] + y_offset]
            fig.add_trace(
                go.Scatter(
                    x=x_values,
                    y=y_values,
                    mode="lines+markers",
                    name=f"{side} · {label}",
                    text=[note, note],
                    customdata=[vote, vote],
                    line={
                        "width": 3,
                        "color": vote_colors.get(vote, "#64748b"),
                        "dash": model_dashes.get(model, "solid"),
                    },
                    marker={
                        "size": 7,
                        "symbol": "diamond" if side == "LONG" else "x",
                        "color": vote_colors.get(vote, "#64748b"),
                    },
                    hovertemplate=(
                        f"{side} · {label}<br>"
                        "Vote: %{customdata}<br>"
                        "%{text}<br>"
                        "%{x|%Y-%m-%d}<br>"
                        "%{y:.2f}%<extra></extra>"
                    ),
                )
            )


def add_signal_markers(
    fig: go.Figure,
    mean_curve: pd.Series,
    x_dates: pd.DatetimeIndex,
    signal: SignalWindow,
    color: str,
    signal_frame: Optional[pd.DataFrame] = None,
) -> None:
    x_values = [x_dates[signal.entry_day], x_dates[signal.exit_day]]
    y_values = [mean_curve.iloc[signal.entry_day], mean_curve.iloc[signal.exit_day]]
    model_text = ""
    if signal_frame is not None and "model_decision" in signal_frame.columns:
        rows = signal_frame.loc[signal_frame["side"] == signal.side]
        if not rows.empty:
            row = rows.iloc[0]
            model_text = f"<br>Modeles: {row['model_decision']} ({row['model_votes']})"
    labels = [f"{signal.side} entree{model_text}", f"{signal.side} sortie{model_text}"]
    day_values = [signal.entry_day, signal.exit_day]
    fig.add_trace(
        go.Scatter(
            x=x_values,
            y=y_values,
            mode="markers",
            name=f"Signal {signal.side}",
            text=labels,
            customdata=day_values,
            hovertemplate=(
                "%{text}<br>"
                "%{x|%Y-%m-%d}<br>"
                "Jour de bourse %{customdata}<br>"
                "%{y:.2f}%<extra></extra>"
            ),
            marker={"size": 11, "color": color},
        )
    )


def print_summary(ticker: str, signals: pd.DataFrame, chart_path: Path) -> None:
    print(f"\nAnalyse saisonniere pour {ticker.upper()}")
    print("=" * 72)
    print(signals.to_string(index=False))
    print("\nFichiers generes:")
    print(f"- Graphique: {chart_path}")
    print(f"- Signaux:   {chart_path.with_name(chart_path.stem + '_signals.csv')}")
    print(f"- Courbes:   {chart_path.with_name(chart_path.stem + '_paths.csv')}")
    print(
        "\nNote: ces signaux sont statistiques, pas des conseils financiers. "
        "Ils doivent etre filtres avec tendance, liquidite, earnings, news et gestion du risque."
    )


def analyze_ticker(
    ticker: str,
    as_of: date,
    end_date: Optional[date] = None,
    years: int = 10,
    min_window: int = 5,
    max_window: int = 30,
    excluded_years: Optional[set[int]] = None,
    prediction_models: Optional[list[str]] = None,
) -> AnalysisResult:
    excluded_years = excluded_years or set()
    prediction_models = parse_prediction_models(prediction_models)
    end_date = end_date or default_end_date(as_of)
    target_start, _ = seasonal_window_for_year(as_of, as_of.year - years + 1, end_date)
    fetch_start = target_start - pd.DateOffset(days=10)
    _, target_end = seasonal_window_for_year(as_of, as_of.year, end_date)
    fetch_end = target_end + pd.DateOffset(days=5)

    prices = download_prices(ticker, fetch_start, fetch_end)
    path_frame, calendar_frame = build_seasonal_paths(prices, as_of, years, excluded_years, end_date)
    long_signal, short_signal = score_windows(
        path_frame,
        calendar_frame,
        min_window=min_window,
        max_window=max_window,
    )
    signal_frame = make_signal_frame([long_signal, short_signal])
    market_path_frame = None
    if "market_residual" in prediction_models or "ensemble" in prediction_models:
        try:
            market_prices = download_prices("SPY", fetch_start, fetch_end)
            market_path_frame, _ = build_seasonal_paths(market_prices, as_of, years, excluded_years, end_date)
        except Exception:
            market_path_frame = None
    signal_frame = add_model_votes(signal_frame, path_frame, market_path_frame, prediction_models)
    trade_plans = build_trade_plans(prices, [long_signal, short_signal], as_of, len(path_frame.index))
    figure = create_figure(ticker, path_frame, long_signal, short_signal, as_of, signal_frame)

    return AnalysisResult(
        ticker=ticker.upper(),
        as_of=as_of,
        path_frame=path_frame,
        calendar_frame=calendar_frame,
        signal_frame=signal_frame,
        trade_plans=trade_plans,
        figure=figure,
    )


def main() -> None:
    args = parse_args()
    as_of = parse_as_of(args.as_of)
    output_dir = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    result = analyze_ticker(
        args.ticker,
        as_of=as_of,
        end_date=parse_end_date(args.end_date, as_of),
        years=args.years,
        min_window=args.min_window,
        max_window=args.max_window,
        excluded_years=parse_excluded_years(args.exclude_years),
    )

    stem = f"{args.ticker.upper()}_{as_of.strftime('%Y_%m')}_seasonality"
    chart_path = output_dir / f"{stem}.html"
    result.figure.write_html(chart_path, include_plotlyjs="cdn")

    result.path_frame.to_csv(output_dir / f"{stem}_paths.csv", index_label="trading_day")
    result.calendar_frame.to_csv(output_dir / f"{stem}_calendar.csv", index=False)
    result.signal_frame.to_csv(output_dir / f"{stem}_signals.csv", index=False)
    print_summary(args.ticker, result.signal_frame, chart_path)


if __name__ == "__main__":
    main()

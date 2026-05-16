from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd
import plotly.graph_objects as go

from seasonal_overlay import download_prices


def run_year_match(ticker: str, as_of: date, years: int = 10) -> dict[str, Any]:
    ticker = ticker.upper()
    target_year = as_of.year
    start_year = target_year - years
    fetch_start = pd.Timestamp(year=start_year, month=1, day=1) - pd.DateOffset(days=10)
    fetch_end = pd.Timestamp(as_of) + pd.DateOffset(days=5)
    prices = download_prices(ticker, fetch_start, fetch_end)

    paths, date_labels = build_ytd_paths(prices, as_of, years)
    if str(target_year) not in paths:
        raise RuntimeError(f"Pas assez de donnees pour {target_year}.")

    current = paths[str(target_year)]
    matches = rank_matches(current, paths, target_year)
    if not matches:
        raise RuntimeError("Pas assez d'annees comparables pour trouver une annee similaire.")

    figure = create_year_match_figure(ticker, as_of, paths, date_labels, matches[0]["year"])
    return {
        "ticker": ticker,
        "as_of": as_of.isoformat(),
        "target_year": target_year,
        "best_match": matches[0],
        "matches": matches,
        "figure": figure,
    }


def build_ytd_paths(
    prices: pd.DataFrame,
    as_of: date,
    years: int,
) -> tuple[dict[str, pd.Series], dict[str, list[str]]]:
    paths: dict[str, pd.Series] = {}
    date_labels: dict[str, list[str]] = {}
    start_year = as_of.year - years

    for year in range(start_year, as_of.year + 1):
        start = pd.Timestamp(year=year, month=1, day=1)
        end_day = min(as_of.day, pd.Timestamp(year=year, month=as_of.month, day=1).days_in_month)
        end = pd.Timestamp(year=year, month=as_of.month, day=end_day) + pd.DateOffset(days=1)
        chunk = prices.loc[(prices.index >= start) & (prices.index < end)].copy()
        if len(chunk) < 20:
            continue

        normalized = (chunk["Close"] / chunk["Close"].iloc[0] - 1.0) * 100.0
        normalized.index = range(len(normalized))
        paths[str(year)] = normalized
        date_labels[str(year)] = chunk.index.strftime("%Y-%m-%d").tolist()

    return paths, date_labels


def rank_matches(current: pd.Series, paths: dict[str, pd.Series], target_year: int) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    current = current.dropna()
    for year, path in paths.items():
        if year == str(target_year):
            continue
        overlap = min(len(current), len(path.dropna()))
        if overlap < 20:
            continue
        current_slice = current.iloc[:overlap]
        prior_slice = path.iloc[:overlap]
        correlation = float(current_slice.corr(prior_slice))
        if pd.isna(correlation):
            correlation = 0.0
        rmse = float(((current_slice - prior_slice) ** 2).mean() ** 0.5)
        final_gap = float(abs(current_slice.iloc[-1] - prior_slice.iloc[-1]))
        score = correlation * 100.0 - rmse * 2.0 - final_gap
        matches.append(
            {
                "year": int(year),
                "correlation_pct": round(correlation * 100.0, 1),
                "rmse_pct": round(rmse, 2),
                "final_gap_pct": round(final_gap, 2),
                "score": round(score, 2),
                "days_compared": int(overlap),
            }
        )

    return sorted(matches, key=lambda row: row["score"], reverse=True)


def create_year_match_figure(
    ticker: str,
    as_of: date,
    paths: dict[str, pd.Series],
    date_labels: dict[str, list[str]],
    best_year: int,
) -> go.Figure:
    fig = go.Figure()
    target_year = str(as_of.year)
    current = paths[target_year]
    x_axis = pd.bdate_range(pd.Timestamp(year=as_of.year, month=1, day=1), periods=len(current))

    for year, path in sorted(paths.items()):
        is_current = year == target_year
        is_best = year == str(best_year)
        color = "#111827" if is_current else ("#0f766e" if is_best else None)
        width = 4 if is_current else (3 if is_best else 1)
        opacity = 1.0 if is_current or is_best else 0.35
        name = f"{year} actuel" if is_current else (f"{year} plus proche" if is_best else year)
        fig.add_trace(
            go.Scatter(
                x=x_axis[: len(path)],
                y=path,
                mode="lines",
                name=name,
                customdata=date_labels[year],
                opacity=opacity,
                line={"width": width, "color": color} if color else {"width": width},
                hovertemplate=(
                    "%{customdata}<br>"
                    "Jour YTD %{pointNumber}<br>"
                    "%{y:.2f}%<extra>%{fullData.name}</extra>"
                ),
            )
        )

    fig.update_layout(
        title=f"{ticker} - annee {as_of.year} vs annees precedentes jusqu'au {as_of.isoformat()}",
        xaxis_title="Calendrier de l'annee courante",
        yaxis_title="Performance depuis le debut d'annee (%)",
        template="plotly_white",
        hovermode="x unified",
        legend_title="Annee",
    )
    return fig

#!/usr/bin/env python3
from __future__ import annotations

import argparse
from datetime import date, datetime

import pandas as pd

from seasonal_overlay import (
    build_seasonal_paths,
    download_prices,
    make_signal_frame,
    parse_end_date,
    parse_excluded_years,
    score_windows,
    seasonal_window_for_year,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Verifie les signaux comme si on etait a une date passee, "
            "en entrainant seulement sur les annees precedentes."
        )
    )
    parser.add_argument("ticker", help="Ticker a verifier, ex: AAPL")
    parser.add_argument("--as-of", required=True, help="Date simulee YYYY-MM-DD")
    parser.add_argument("--end-date", default=None, help="Date de fin de fenetre YYYY-MM-DD")
    parser.add_argument("--years", type=int, default=10, help="Nombre d'annees historiques")
    parser.add_argument("--min-window", type=int, default=5)
    parser.add_argument("--max-window", type=int, default=30)
    parser.add_argument("--exclude-years", type=str, default="", help="Annees a exclure, ex: 2020,2022")
    return parser.parse_args()


def parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def evaluate_signal(prices: pd.DataFrame, signal: dict, as_of: date) -> dict:
    entry_month, entry_day = [int(part) for part in signal["entry_month_day"].split("-")]
    exit_month, exit_day = [int(part) for part in signal["exit_month_day"].split("-")]

    entry_target = pd.Timestamp(year=as_of.year, month=entry_month, day=entry_day)
    exit_target = pd.Timestamp(year=as_of.year, month=exit_month, day=exit_day)
    if exit_target < entry_target:
        exit_target = exit_target + pd.DateOffset(years=1)

    available = prices.loc[prices.index >= pd.Timestamp(as_of)].copy()
    entry_rows = available.loc[available.index >= entry_target]
    exit_rows = available.loc[available.index >= exit_target]

    if entry_rows.empty:
        return {
            **signal,
            "actual_entry_date": None,
            "actual_exit_date": None,
            "actual_return_pct": None,
            "status": "entry_not_reached",
        }

    entry_date = entry_rows.index[0]
    entry_price = float(entry_rows.iloc[0]["Close"])

    if exit_rows.empty:
        exit_date = available.index[-1]
        exit_price = float(available.iloc[-1]["Close"])
        status = "open_marked_to_today"
    else:
        exit_date = exit_rows.index[0]
        exit_price = float(exit_rows.iloc[0]["Close"])
        status = "closed"

    raw_return = (exit_price / entry_price - 1.0) * 100.0
    actual_return = raw_return if signal["side"] == "LONG" else -raw_return

    return {
        **signal,
        "actual_entry_date": entry_date.strftime("%Y-%m-%d"),
        "actual_exit_date": exit_date.strftime("%Y-%m-%d"),
        "actual_entry_close": round(entry_price, 2),
        "actual_exit_close": round(exit_price, 2),
        "actual_return_pct": round(actual_return, 2),
        "status": status,
    }


def run_walk_forward_check(
    ticker: str,
    as_of: date,
    end_date: date | None = None,
    years: int = 10,
    min_window: int = 5,
    max_window: int = 30,
    excluded_years: set[int] | None = None,
) -> dict:
    excluded_years = excluded_years or set()
    end_date = end_date or parse_end_date(None, as_of)
    training_as_of = date(as_of.year - 1, as_of.month, as_of.day)

    target_start, _ = seasonal_window_for_year(training_as_of, training_as_of.year - years + 1, end_date)
    _, actual_end = seasonal_window_for_year(as_of, as_of.year, end_date)
    fetch_start = target_start - pd.DateOffset(days=10)
    fetch_end = max(pd.Timestamp(date.today()), actual_end) + pd.DateOffset(days=5)

    prices = download_prices(ticker, fetch_start, fetch_end)
    training_prices = prices.loc[prices.index < pd.Timestamp(as_of)].copy()
    path_frame, calendar_frame = build_seasonal_paths(training_prices, training_as_of, years, excluded_years, end_date)
    long_signal, short_signal = score_windows(
        path_frame,
        calendar_frame,
        min_window=min_window,
        max_window=max_window,
    )
    signal_frame = make_signal_frame([long_signal, short_signal])
    signals = signal_frame.to_dict(orient="records")
    evaluated = [evaluate_signal(prices, signal, as_of) for signal in signals]

    conclusion = build_conclusion(evaluated)
    command = (
        f"python walk_forward_check.py {ticker.upper()} --as-of {as_of.isoformat()} "
        f"--end-date {end_date.isoformat()} --years {years} --min-window {min_window} --max-window {max_window}"
    )
    if excluded_years:
        command += f" --exclude-years {','.join(str(year) for year in sorted(excluded_years))}"

    return {
        "ticker": ticker.upper(),
        "simulated_date": as_of.isoformat(),
        "window_end_date": end_date.isoformat(),
        "training_start_year": training_as_of.year - years + 1,
        "training_end_year": training_as_of.year,
        "verified_from": as_of.isoformat(),
        "verified_to": date.today().isoformat(),
        "excluded_years": sorted(excluded_years),
        "results": evaluated,
        "command": command,
        "conclusion": conclusion,
        "export_text": build_export_text(
            ticker=ticker.upper(),
            as_of=as_of,
            end_date=end_date,
            years=years,
            min_window=min_window,
            max_window=max_window,
            training_start_year=training_as_of.year - years + 1,
            training_end_year=training_as_of.year,
            verified_to=date.today(),
            excluded_years=sorted(excluded_years),
            results=evaluated,
            command=command,
            conclusion=conclusion,
        ),
    }


def build_conclusion(results: list[dict]) -> dict:
    completed = [
        row for row in results
        if row.get("actual_return_pct") is not None
    ]
    total_return = round(sum(float(row["actual_return_pct"]) for row in completed), 2)
    positives = sum(1 for row in completed if float(row["actual_return_pct"]) > 0)
    tested = len(completed)

    if tested and positives == tested and total_return > 0:
        verdict = "conclusive"
        title = "Test concluant"
        message = (
            f"Tous les signaux testes sont gagnants ({positives}/{tested}) "
            f"et le total est positif ({total_return:.2f}%)."
        )
    elif tested and positives > 0 and total_return > 0:
        verdict = "partial"
        title = "Test partiellement concluant"
        losers = tested - positives
        message = (
            f"Le resultat total est positif ({total_return:.2f}%), mais seulement "
            f"{positives}/{tested} signal(s) sont gagnants. {losers} signal(s) n'ont pas fonctionne."
        )
    else:
        verdict = "not_conclusive"
        title = "Test non concluant"
        message = (
            f"Le total des resultats testes n'est pas positif ({total_return:.2f}%), "
            f"avec {positives}/{tested} signal(s) gagnant(s)."
        )
    return {
        "is_conclusive": verdict == "conclusive",
        "is_partial": verdict == "partial",
        "verdict": verdict,
        "title": title,
        "message": message,
        "total_return_pct": total_return,
        "positive_signals": positives,
        "tested_signals": tested,
    }


def build_export_text(
    ticker: str,
    as_of: date,
    end_date: date,
    years: int,
    min_window: int,
    max_window: int,
    training_start_year: int,
    training_end_year: int,
    verified_to: date,
    excluded_years: list[int],
    results: list[dict],
    command: str,
    conclusion: dict,
) -> str:
    lines = [
        command,
        "",
        "# Resume",
        f"# {ticker} | date simulee {as_of.isoformat()}",
        f"# Fenetre {as_of.isoformat()} -> {end_date.isoformat()}",
        f"# Entrainement {training_start_year}-{training_end_year}",
        f"# Annees exclues {', '.join(str(year) for year in excluded_years) if excluded_years else 'aucune'}",
        f"# Verification {as_of.isoformat()} -> {verified_to.isoformat()}",
        "",
        "# Conclusion",
        f"# {conclusion['title']}",
        f"# {conclusion['message']}",
        "",
        "# Resultats",
    ]
    for row in results:
        lines.append(
            f"{row['side']}: signal {row['entry_month_day']}->{row['exit_month_day']}, "
            f"reel {row.get('actual_entry_date') or '-'}->{row.get('actual_exit_date') or '-'}, "
            f"prix {row.get('actual_entry_close') or '-'}->{row.get('actual_exit_close') or '-'}, "
            f"resultat {row.get('actual_return_pct') if row.get('actual_return_pct') is not None else '-'}%, "
            f"statut {row.get('status') or '-'}"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    args = parse_args()
    as_of = parse_date(args.as_of)
    end_date = parse_end_date(args.end_date, as_of)
    check = run_walk_forward_check(
        args.ticker,
        as_of=as_of,
        end_date=end_date,
        years=args.years,
        min_window=args.min_window,
        max_window=args.max_window,
        excluded_years=parse_excluded_years(args.exclude_years),
    )

    print(f"\nVerification hors echantillon pour {check['ticker']}")
    print(f"Date simulee: {check['simulated_date']}")
    print(f"Entrainement utilise: {check['training_start_year']}-{check['training_end_year']}")
    print(f"Periode reelle verifiee: {check['verified_from']} -> {check['verified_to']}")
    print("=" * 92)
    print(pd.DataFrame(check["results"]).to_string(index=False))


if __name__ == "__main__":
    main()

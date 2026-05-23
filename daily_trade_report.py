#!/usr/bin/env python3
from __future__ import annotations

from trade_tracker import send_daily_trade_report


def main() -> None:
    report = send_daily_trade_report()
    print(f"Rapport envoye a {report['sent_to']}: {len(report['analyses'])} trade(s) actif(s).")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""REYES Trading: EMA200/EMA20 + RSI14 cross-50 strategy.

Signals are evaluated only after a candle closes. Entry is the next candle open;
the one-minute result is measured at that next candle's close. This is a research
backtest, not a broker execution engine or a promise of profitability.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import pandas as pd

REQUIRED = {"time", "open", "high", "low", "close"}


def load_candles(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    missing = REQUIRED - set(df.columns)
    if missing:
        raise ValueError(f"CSV missing columns: {sorted(missing)}")
    df = df[list(REQUIRED)].copy()
    df["time"] = pd.to_datetime(df["time"], errors="coerce", utc=True)
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna().sort_values("time").drop_duplicates("time").reset_index(drop=True)
    if len(df) < 250:
        raise ValueError("Need at least 250 valid one-minute candles for EMA200 warm-up.")
    return df


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    delta = out["close"].diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    avg_loss = loss.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    rs = avg_gain / avg_loss.replace(0, float("nan"))
    out["rsi14"] = 100 - (100 / (1 + rs))
    out["ema20"] = out["close"].ewm(span=20, adjust=False).mean()
    out["ema200"] = out["close"].ewm(span=200, adjust=False).mean()
    prev_rsi = out["rsi14"].shift(1)
    call = (
        (out["close"] > out["ema200"])
        & (out["close"] > out["ema20"])
        & (prev_rsi <= 50)
        & (out["rsi14"] > 50)
    )
    put = (
        (out["close"] < out["ema200"])
        & (out["close"] < out["ema20"])
        & (prev_rsi >= 50)
        & (out["rsi14"] < 50)
    )
    out["signal"] = ""
    out.loc[call, "signal"] = "CALL"
    out.loc[put, "signal"] = "PUT"
    return out


def make_trades(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for i in range(len(df) - 1):
        side = df.at[i, "signal"]
        if side not in ("CALL", "PUT"):
            continue
        entry_bar = df.iloc[i + 1]
        # Reject missing/non-consecutive candles; never silently bridge gaps.
        if (entry_bar["time"] - df.at[i, "time"]).total_seconds() != 60:
            continue
        entry = float(entry_bar["open"])
        expiry = float(entry_bar["close"])
        if side == "CALL":
            outcome = "WIN" if expiry > entry else "LOSS"
        else:
            outcome = "WIN" if expiry < entry else "LOSS"
        rows.append({
            "signal_time_utc": df.at[i, "time"].isoformat(),
            "side": side,
            "entry_time_utc": entry_bar["time"].isoformat(),
            "entry_open": entry,
            "expiry_close": expiry,
            "outcome": outcome,
            "rsi14": float(df.at[i, "rsi14"]),
            "ema20": float(df.at[i, "ema20"]),
            "ema200": float(df.at[i, "ema200"]),
        })
    return pd.DataFrame(rows, columns=[\n        "signal_time_utc", "side", "entry_time_utc", "entry_open",\n        "expiry_close", "outcome", "rsi14", "ema20", "ema200",\n    ])\n\n\ndef summarize(trades: pd.DataFrame) -> dict:
    n = len(trades)
    wins = int((trades["outcome"] == "WIN").sum()) if n else 0
    losses = n - wins
    streak = max_streak = 0
    for result in trades.get("outcome", []):
        if result == "LOSS":
            streak += 1
            max_streak = max(max_streak, streak)
        else:
            streak = 0
    return {
        "trades": n,
        "wins": wins,
        "losses": losses,
        "win_rate_pct": round(100 * wins / n, 2) if n else None,
        "max_consecutive_losses": max_streak,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("csv", help="CSV with time,open,high,low,close")
    parser.add_argument("--out-dir", default="reports")
    args = parser.parse_args()

    candles = add_indicators(load_candles(args.csv))
    trades = make_trades(candles)
    split_at = int(len(candles) * 0.70)
    split_time = candles.iloc[split_at]["time"]
    train = trades[pd.to_datetime(trades["signal_time_utc"], utc=True) < split_time] if len(trades) else trades
    test = trades[pd.to_datetime(trades["signal_time_utc"], utc=True) >= split_time] if len(trades) else trades

    report = {
        "strategy": "EMA200 trend + EMA20 filter + RSI14 cross of 50",
        "entry": "next one-minute candle open after signal candle closes",
        "expiry": "close of that entry candle (one minute)",
        "data_rows": int(len(candles)),
        "data_start_utc": candles.iloc[0]["time"].isoformat(),
        "data_end_utc": candles.iloc[-1]["time"].isoformat(),
        "chronological_split": "70% train / 30% holdout by candle timestamp",
        "train": summarize(train),
        "holdout": summarize(test),
        "all": summarize(trades),
        "limitations": [
            "Historical results do not predict future performance.",
            "No broker payout, spread, slippage, latency, or execution rejection is modeled.",
            "A tie candle is counted as a loss, conservatively.",
            "This script does not place trades or send live trading signals.",
        ],
    }
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    trades.to_csv(out / "trades.csv", index=False)
    (out / "backtest.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

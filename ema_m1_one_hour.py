#!/usr/bin/env python3
"""REYES EMA M1 one-hour scanner. Signals only; never places trades."""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import requests

SYMBOL = "EUR/USD"
INTERVAL = "1min"
API_URL = "https://api.twelvedata.com/time_series"
RUN_SECONDS = 60 * 60
POLL_SECONDS = 60


def get_candles() -> pd.DataFrame:
    key = os.environ.get("TWELVE_DATA_API_KEY")
    if not key:
        raise RuntimeError("Missing TWELVE_DATA_API_KEY GitHub secret")
    response = requests.get(API_URL, params={
        "symbol": SYMBOL,
        "interval": INTERVAL,
        "outputsize": 300,
        "timezone": "UTC",
        "order": "ASC",
        "format": "JSON",
        "apikey": key,
    }, timeout=25)
    response.raise_for_status()
    payload = response.json()
    if "values" not in payload:
        raise RuntimeError(f"Twelve Data returned no candles: {payload.get('message', payload)}")
    df = pd.DataFrame(payload["values"]).rename(columns={"datetime": "time"})
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["time"] = pd.to_datetime(df["time"], utc=True, errors="coerce")
    return (df.dropna(subset=["time", "open", "high", "low", "close"])
              .sort_values("time").drop_duplicates("time").reset_index(drop=True))


def evaluate(df: pd.DataFrame):
    now = pd.Timestamp.now(tz="UTC")
    # Provider timestamps are candle opening times; only use fully closed M1 bars.
    df = df[df["time"] + pd.Timedelta(minutes=1) <= now].copy()
    if len(df) < 220:
        raise RuntimeError(f"Insufficient closed candles for EMA200 warm-up: {len(df)}")
    latest_time = df.iloc[-1]["time"]
    age = (now - (latest_time + pd.Timedelta(minutes=1))).total_seconds()
    if age > 180:
        raise RuntimeError(f"Market data stale: latest closed candle is {age:.0f}s old")

    close = df["close"]
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    avg_loss = loss.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    rs = avg_gain / avg_loss.replace(0, float("nan"))
    rsi = 100 - (100 / (1 + rs))
    ema20 = close.ewm(span=20, adjust=False).mean()
    ema200 = close.ewm(span=200, adjust=False).mean()

    i = len(df) - 1
    if pd.isna(rsi.iloc[i]) or pd.isna(rsi.iloc[i - 1]):
        return None, latest_time, None
    side = None
    if (close.iloc[i] > ema200.iloc[i] and close.iloc[i] > ema20.iloc[i]
            and rsi.iloc[i - 1] <= 50 and rsi.iloc[i] > 50):
        side = "CALL"
    elif (close.iloc[i] < ema200.iloc[i] and close.iloc[i] < ema20.iloc[i]
            and rsi.iloc[i - 1] >= 50 and rsi.iloc[i] < 50):
        side = "PUT"
    metrics = (float(rsi.iloc[i]), float(ema20.iloc[i]), float(ema200.iloc[i]), float(close.iloc[i]))
    return side, latest_time, metrics


def send_telegram(message: str) -> None:
    token = os.environ.get("TELEGRAM_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise RuntimeError("Missing TELEGRAM_TOKEN or TELEGRAM_CHAT_ID GitHub secret")
    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={"chat_id": chat_id, "text": message},
        timeout=20,
    )
    response.raise_for_status()
    if not response.json().get("ok"):
        raise RuntimeError("Telegram did not confirm message")


def main() -> None:
    started = time.monotonic()
    deadline = started + RUN_SECONDS
    last_checked_candle = None
    last_sent_candle = None
    print("REYES EMA M1 scanner started; duration 60 minutes; alerts only, no orders.")
    while time.monotonic() < deadline:
        cycle_started = time.monotonic()
        try:
            candles = get_candles()
            side, candle_time, metrics = evaluate(candles)
            candle_id = candle_time.isoformat()
            if candle_id != last_checked_candle:
                last_checked_candle = candle_id
                local_time = candle_time.tz_convert("America/Guayaquil").strftime("%Y-%m-%d %H:%M:%S")
                if side and candle_id != last_sent_candle:
                    rsi_value, ema20_value, ema200_value, close_value = metrics
                    message = (
                        f"📊 REYES TRADING — ALERTA M1 (DEMO)\n"
                        f"Par: EUR/USD (feed no OTC)\n"
                        f"Señal: {side}\n"
                        f"Temporalidad: M1 | expiración de referencia: 1 minuto\n"
                        f"Vela cerrada: {local_time} Ecuador\n"
                        f"RSI(14): {rsi_value:.2f}\n"
                        f"EMA20: {ema20_value:.5f} | EMA200: {ema200_value:.5f}\n"
                        f"Cierre: {close_value:.5f}\n"
                        "Confirmación: precio sobre/bajo EMA20 y EMA200 + cruce RSI 50.\n"
                        "Revisar manualmente; no garantiza resultado y no ejecuta operaciones."
                    )
                    send_telegram(message)
                    last_sent_candle = candle_id
                    print(f"Telegram confirmed {side} at {local_time}")
                else:
                    print(f"{candle_id}: no qualifying signal")
            else:
                print(f"{candle_id}: candle already checked; waiting for next close")
        except Exception as exc:
            # Continue the hour but make data/API failures visible in the Actions log.
            print(f"SCAN ERROR: {type(exc).__name__}: {exc}")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(POLL_SECONDS, remaining))
    print("REYES EMA M1 scanner finished after the one-hour session.")


if __name__ == "__main__":
    main()

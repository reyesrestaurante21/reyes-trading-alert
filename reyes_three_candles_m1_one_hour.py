#!/usr/bin/env python3
"""REYES TRADING — 3 consecutive M1 candles. Alerts only; never places orders."""
from __future__ import annotations
import os
import time
import requests
import pandas as pd

SYMBOL = "EUR/USD"
API_URL = "https://api.twelvedata.com/time_series"
RUN_SECONDS = 60 * 60
POLL_SECONDS = 10


def fetch_closed_candles() -> tuple[pd.DataFrame, pd.Timestamp]:
    api_key = os.environ.get("TWELVE_DATA_API_KEY")
    if not api_key:
        raise RuntimeError("Missing TWELVE_DATA_API_KEY GitHub secret")
    response = requests.get(API_URL, params={
        "symbol": SYMBOL,
        "interval": "1min",
        "outputsize": 10,
        "timezone": "UTC",
        "order": "ASC",
        "format": "JSON",
        "apikey": api_key,
    }, timeout=20)
    response.raise_for_status()
    payload = response.json()
    if "values" not in payload:
        raise RuntimeError(f"Twelve Data returned no candles: {payload.get('message', payload)}")

    df = pd.DataFrame(payload["values"]).rename(columns={"datetime": "time"})
    df["time"] = pd.to_datetime(df["time"], utc=True, errors="coerce")
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = (df.dropna(subset=["time", "open", "high", "low", "close"])
            .sort_values("time").drop_duplicates("time").reset_index(drop=True))

    now = pd.Timestamp.now(tz="UTC")
    closed = df[df["time"] + pd.Timedelta(minutes=1) <= now].copy().reset_index(drop=True)
    if len(closed) < 3:
        raise RuntimeError("Fewer than 3 fully closed M1 candles received")
    latest_close_time = closed.iloc[-1]["time"] + pd.Timedelta(minutes=1)
    age = (now - latest_close_time).total_seconds()
    if age > 120:
        raise RuntimeError(f"Market feed stale: last candle closed {age:.0f}s ago")
    return closed, now


def signal_from_last_three(df: pd.DataFrame) -> tuple[str | None, str]:
    """Three completed non-doji candles, all same color. No indicators or filters."""
    last = df.tail(3)
    bullish = (last["close"] > last["open"]).all()
    bearish = (last["close"] < last["open"]).all()
    candle_id = last.iloc[-1]["time"].isoformat()
    if bullish:
        return "CALL", candle_id
    if bearish:
        return "PUT", candle_id
    return None, candle_id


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
    deadline = time.monotonic() + RUN_SECONDS
    last_checked_candle = None
    last_alerted_candle = None
    print("REYES TRADING — 3 consecutive M1 candles scanner started.")
    while time.monotonic() < deadline:
        try:
            candles, _ = fetch_closed_candles()
            side, candle_id = signal_from_last_three(candles)
            if candle_id != last_checked_candle:
                last_checked_candle = candle_id
                third_candle_close_time = pd.Timestamp(candle_id) + pd.Timedelta(minutes=1)
                local = third_candle_close_time.tz_convert("America/Guayaquil").strftime("%Y-%m-%d %H:%M:%S")
                if side and candle_id != last_alerted_candle:
                    direction = "3 velas verdes consecutivas" if side == "CALL" else "3 velas rojas consecutivas"
                    message = (
                        "🟢 REYES TRADING — SEÑAL M1\n"
                        "Par: EUR/USD\n"
                        f"Señal: {side}\n"
                        f"Confirmación: {direction}\n"
                        f"Tercera vela cerrada: {local} (Ecuador)\n"
                        "Entrada de referencia: al cierre de la tercera vela.\n"
                        "Expiración de referencia: 1 minuto.\n"
                        "Solo alerta informativa; no ejecuta operaciones ni garantiza resultados."
                    )
                    send_telegram(message)
                    last_alerted_candle = candle_id
                    print(f"Telegram confirmed: {side} — {local} Ecuador")
                else:
                    print(f"{candle_id}: no three-candle continuation signal")
        except Exception as exc:
            print(f"SCAN ERROR: {type(exc).__name__}: {exc}")
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(POLL_SECONDS, remaining))
    print("REYES TRADING — one-hour session finished.")


if __name__ == "__main__":
    main()

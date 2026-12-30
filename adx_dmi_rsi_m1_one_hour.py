#!/usr/bin/env python3
"""REYES ADX/DMI/RSI M1 one-hour scanner. Alerts only; never places trades."""
from __future__ import annotations

import os
import time

import pandas as pd
import requests

SYMBOL = "EUR/USD"
INTERVAL = "1min"
API_URL = "https://api.twelvedata.com/time_series"
RUN_SECONDS = 60 * 60
POLL_SECONDS = 60
PERIOD = 10
ADX_MIN = 20.0


def get_candles() -> pd.DataFrame:
    key = os.environ.get("TWELVE_DATA_API_KEY")
    if not key:
        raise RuntimeError("Missing TWELVE_DATA_API_KEY GitHub secret")
    response = requests.get(API_URL, params={
        "symbol": SYMBOL, "interval": INTERVAL, "outputsize": 300,
        "timezone": "UTC", "order": "ASC", "format": "JSON", "apikey": key,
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


def wilder(series: pd.Series, period: int = PERIOD) -> pd.Series:
    return series.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def evaluate(raw: pd.DataFrame):
    now = pd.Timestamp.now(tz="UTC")
    # Do not calculate from the still-forming candle.
    df = raw[raw["time"] + pd.Timedelta(minutes=1) <= now].copy().reset_index(drop=True)
    if len(df) < 3 * PERIOD + 5:
        raise RuntimeError(f"Not enough completed M1 candles to warm up ADX/RSI: {len(df)}")
    candle_time = df.iloc[-1]["time"]
    age = (now - (candle_time + pd.Timedelta(minutes=1))).total_seconds()
    if age > 180:
        raise RuntimeError(f"Market data stale: latest closed candle is {age:.0f}s old")

    high, low, close = df["high"], df["low"], df["close"]
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(0.0, index=df.index)
    minus_dm = pd.Series(0.0, index=df.index)
    plus_dm[(up_move > down_move) & (up_move > 0)] = up_move
    minus_dm[(down_move > up_move) & (down_move > 0)] = down_move

    prev_close = close.shift(1)
    tr = pd.concat([
        high - low, (high - prev_close).abs(), (low - prev_close).abs()
    ], axis=1).max(axis=1)
    atr = wilder(tr)
    plus_di = 100 * wilder(plus_dm) / atr.replace(0, float("nan"))
    minus_di = 100 * wilder(minus_dm) / atr.replace(0, float("nan"))
    di_sum = (plus_di + minus_di).replace(0, float("nan"))
    dx = 100 * (plus_di - minus_di).abs() / di_sum
    adx = wilder(dx)

    change = close.diff()
    avg_gain = wilder(change.clip(lower=0))
    avg_loss = wilder(-change.clip(upper=0))
    rs = avg_gain / avg_loss.replace(0, float("nan"))
    rsi = 100 - 100 / (1 + rs)

    i = len(df) - 1
    needed = [adx.iloc[i], plus_di.iloc[i], minus_di.iloc[i],
              plus_di.iloc[i - 1], minus_di.iloc[i - 1], rsi.iloc[i]]
    if any(pd.isna(v) for v in needed):
        return None, candle_time, None

    bullish = close.iloc[i] > df["open"].iloc[i]
    bearish = close.iloc[i] < df["open"].iloc[i]
    adx_ok = adx.iloc[i] > ADX_MIN
    call = (adx_ok and plus_di.iloc[i - 1] <= minus_di.iloc[i - 1]
            and plus_di.iloc[i] > minus_di.iloc[i] and bullish and rsi.iloc[i] > 50)
    put = (adx_ok and minus_di.iloc[i - 1] <= plus_di.iloc[i - 1]
           and minus_di.iloc[i] > plus_di.iloc[i] and bearish and rsi.iloc[i] < 50)

    side = "CALL" if call else "PUT" if put else None
    metrics = {
        "adx": float(adx.iloc[i]), "plus_di": float(plus_di.iloc[i]),
        "minus_di": float(minus_di.iloc[i]), "rsi": float(rsi.iloc[i]),
        "close": float(close.iloc[i]),
    }
    return side, candle_time, metrics


def send_telegram(message: str) -> None:
    token = os.environ.get("TELEGRAM_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise RuntimeError("Missing TELEGRAM_TOKEN or TELEGRAM_CHAT_ID GitHub secret")
    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={"chat_id": chat_id, "text": message}, timeout=20,
    )
    response.raise_for_status()
    if not response.json().get("ok"):
        raise RuntimeError("Telegram did not confirm message")


def main() -> None:
    deadline = time.monotonic() + RUN_SECONDS
    last_checked_candle = None
    last_sent_candle = None
    print("REYES ADX/DMI/RSI M1 scanner started for 60 minutes. Alerts only.")
    while time.monotonic() < deadline:
        try:
            candles = get_candles()
            side, candle_time, m = evaluate(candles)
            candle_id = candle_time.isoformat()
            if candle_id != last_checked_candle:
                last_checked_candle = candle_id
                local_time = candle_time.tz_convert("America/Guayaquil").strftime("%Y-%m-%d %H:%M:%S")
                if side and candle_id != last_sent_candle:
                    message = (
                        f"📊 REYES TRADING — ALERTA M1\n"
                        f"Par: EUR/USD (feed no OTC)\nSeñal: {side}\n"
                        f"Vela cerrada: {local_time} Ecuador\n"
                        f"ADX(14): {m['adx']:.2f} (>25)\n"
                        f"+DI(14): {m['plus_di']:.2f} | -DI(14): {m['minus_di']:.2f}\n"
                        f"RSI(14): {m['rsi']:.2f}\nCierre: {m['close']:.5f}\n"
                        "Reglas: cruce DI + ADX>20 + vela del mismo sentido + RSI sobre/bajo 50.\n"
                        "Referencia: entrada en la siguiente vela; expiración 1 minuto.\n"
                        "M1 es una adaptación experimental: el mejor resultado histórico fue en M5. "
                        "No garantiza resultados ni ejecuta operaciones."
                    )
                    send_telegram(message)
                    last_sent_candle = candle_id
                    print(f"Telegram confirmed {side} at {local_time}")
                else:
                    print(f"{candle_id}: no qualifying ADX/DMI/RSI signal")
            else:
                print(f"{candle_id}: already checked; waiting for next closed candle")
        except Exception as exc:
            print(f"SCAN ERROR: {type(exc).__name__}: {exc}")
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(POLL_SECONDS, remaining))
    print("REYES ADX/DMI/RSI M1 one-hour session finished.")


if __name__ == "__main__":
    main()

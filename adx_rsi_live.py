#!/usr/bin/env python3
"""REYES ADX PRO: closed-candle EUR/USD M5 signal scanner.

Signals only. No broker connection and no automatic order placement.
CALL/PUT conditions: ADX(14)>25, DI crossover, candle direction, RSI(14)
above/below 50. Uses only fully closed provider candles.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

SYMBOL = "EUR/USD"
INTERVAL = "5min"
PERIOD = 14
STATE_PATH = Path("state/last_signal.json")
API_URL = "https://api.twelvedata.com/time_series"


def get_candles() -> pd.DataFrame:
    key = os.environ.get("TWELVE_DATA_API_KEY")
    if not key:
        raise RuntimeError("Missing TWELVE_DATA_API_KEY GitHub secret")
    response = requests.get(API_URL, params={
        "symbol": SYMBOL, "interval": INTERVAL, "outputsize": 120,
        "timezone": "UTC", "order": "ASC", "format": "JSON", "apikey": key,
    }, timeout=30)
    response.raise_for_status()
    payload = response.json()
    if "values" not in payload:
        raise RuntimeError(f"Twelve Data returned no candles: {payload.get('message', payload)}")
    df = pd.DataFrame(payload["values"]).rename(columns={"datetime": "time"})
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["time"] = pd.to_datetime(df["time"], utc=True, errors="coerce")
    df = df.dropna(subset=["time", "open", "high", "low", "close"])
    return df.sort_values("time").drop_duplicates("time").reset_index(drop=True)


def indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    high, low, close = out["high"], out["low"], out["close"]
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
    minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)
    tr = pd.concat([
        high - low, (high - close.shift()).abs(), (low - close.shift()).abs()
    ], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / PERIOD, adjust=False, min_periods=PERIOD).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1 / PERIOD, adjust=False, min_periods=PERIOD).mean() / atr
    minus_di = 100 * minus_dm.ewm(alpha=1 / PERIOD, adjust=False, min_periods=PERIOD).mean() / atr
    denominator = (plus_di + minus_di).replace(0, float("nan"))
    dx = 100 * (plus_di - minus_di).abs() / denominator
    out["plus_di"] = plus_di
    out["minus_di"] = minus_di
    out["adx"] = dx.ewm(alpha=1 / PERIOD, adjust=False, min_periods=PERIOD).mean()

    change = close.diff()
    gain = change.clip(lower=0)
    loss = -change.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / PERIOD, adjust=False, min_periods=PERIOD).mean()
    avg_loss = loss.ewm(alpha=1 / PERIOD, adjust=False, min_periods=PERIOD).mean()
    rs = avg_gain / avg_loss.replace(0, float("nan"))
    out["rsi"] = 100 - (100 / (1 + rs))
    return out


def read_state() -> dict:
    if not STATE_PATH.exists():
        return {}
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def send_telegram(message: str) -> None:
    token = os.environ.get("TELEGRAM_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise RuntimeError("Missing TELEGRAM_TOKEN or TELEGRAM_CHAT_ID GitHub secret")
    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={"chat_id": chat_id, "text": message},
        timeout=25,
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram did not confirm message: {payload}")


def main() -> None:
    df = get_candles()
    if len(df) < 50:
        raise RuntimeError(f"Not enough M5 candles returned: {len(df)}")
    now = pd.Timestamp.now(tz="UTC")
    # Twelve Data timestamps mark the candle opening time. Ignore an unfinished bar.
    df = df[df["time"] + pd.Timedelta(minutes=5) <= now].copy()
    if len(df) < 3:
        print("No signal: waiting for enough completed candles.")
        return
    latest = indicators(df).iloc[-1]
    previous = indicators(df).iloc[-2]
    age_minutes = (now - (latest["time"] + pd.Timedelta(minutes=5))).total_seconds() / 60
    if age_minutes > 12:
        print(f"No signal: latest completed candle is stale ({age_minutes:.1f} minutes).")
        return

    side = None
    if (
        latest["adx"] > 25
        and previous["plus_di"] <= previous["minus_di"]
        and latest["plus_di"] > latest["minus_di"]
        and latest["close"] > latest["open"]
        and latest["rsi"] > 50
    ):
        side = "CALL"
    elif (
        latest["adx"] > 25
        and previous["minus_di"] <= previous["plus_di"]
        and latest["minus_di"] > latest["plus_di"]
        and latest["close"] < latest["open"]
        and latest["rsi"] < 50
    ):
        side = "PUT"

    if not side:
        print("No valid REYES ADX PRO signal on the latest closed candle.")
        return

    candle_time = latest["time"].isoformat()
    signal_id = f"{SYMBOL}|M5|{candle_time}|{side}"
    state = read_state()
    if state.get("last_signal_id") == signal_id:
        print("Duplicate signal suppressed.")
        return

    local_time = latest["time"].tz_convert("America/Guayaquil").strftime("%Y-%m-%d %H:%M:%S")
    message = (
        f"🟡 REYES ADX PRO — SEÑAL DEMO\n"
        f"Par: EUR/USD (no OTC)\n"
        f"Dirección: {side}\n"
        f"Temporalidad: M5 | Expiración de referencia: 5 minutos\n"
        f"Vela cerrada: {local_time} (Ecuador)\n"
        f"ADX(14): {latest['adx']:.2f} | RSI(14): {latest['rsi']:.2f}\n"
        f"DI+: {latest['plus_di']:.2f} | DI-: {latest['minus_di']:.2f}\n"
        f"Cierre de señal: {latest['close']:.5f}\n"
        f"Filtros: ADX>25, cruce DMI, vela confirmatoria y RSI {'>50' if side == 'CALL' else '<50'}.\n"
        f"Solo alerta para revisión manual en demo. No ejecuta operaciones."
    )
    send_telegram(message)
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps({
        "last_signal_id": signal_id,
        "last_signal_sent_utc": datetime.now(timezone.utc).isoformat(),
    }, indent=2), encoding="utf-8")
    print(f"Telegram confirmed signal {signal_id}")


if __name__ == "__main__":
    main()

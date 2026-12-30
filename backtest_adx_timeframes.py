#!/usr/bin/env python3
"""REYES ADX/DMI/RSI timeframe and parameter comparison. No live trading."""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import requests
import pandas as pd

API_URL = "https://api.twelvedata.com/time_series"
SYMBOL = "EUR/USD"
CONFIGS = [
    ("original_ADX25_P14", 14, 25.0),
    ("ajustada_ADX20_P10", 10, 20.0),
    ("sensible_ADX18_P10", 10, 18.0),
]
TIMEFRAMES = [1, 3, 5, 15]

def fetch_data() -> pd.DataFrame:
    key = os.environ.get("TWELVE_DATA_API_KEY")
    if not key:
        raise RuntimeError("Falta el secreto TWELVE_DATA_API_KEY en GitHub Actions.")
    r = requests.get(API_URL, params={
        "symbol": SYMBOL, "interval": "1min", "outputsize": 5000,
        "timezone": "UTC", "order": "ASC", "format": "JSON", "apikey": key,
    }, timeout=40)
    r.raise_for_status()
    payload = r.json()
    if "values" not in payload:
        raise RuntimeError(f"Twelve Data no devolvió velas: {payload.get('message', payload)}")
    df = pd.DataFrame(payload["values"]).rename(columns={"datetime":"time"})
    for c in ["open","high","low","close"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["time"] = pd.to_datetime(df["time"], utc=True, errors="coerce")
    df = df.dropna(subset=["time","open","high","low","close"])
    df = df.sort_values("time").drop_duplicates("time").set_index("time")\n    # Exclude the currently forming M1 candle from every timeframe comparison.\n    completed_before = pd.Timestamp.now(tz="UTC").floor("min")\n    return df[df.index < completed_before]

def aggregate(df: pd.DataFrame, minutes: int) -> pd.DataFrame:
    if minutes == 1:
        return df.reset_index()
    rule = f"{minutes}min"
    grouped = df.resample(rule, origin="start_day", closed="left", label="left")
    out = grouped.agg(open=("open","first"), high=("high","max"),
                      low=("low","min"), close=("close","last"),
                      count=("close","count"))
    # Keep only complete timeframe candles; never use partial bars.
    out = out[out["count"] == minutes].drop(columns="count")
    return out.dropna().reset_index()

def wilder(s: pd.Series, period: int) -> pd.Series:
    return s.ewm(alpha=1/period, adjust=False, min_periods=period).mean()

def run_backtest(bars: pd.DataFrame, period: int, threshold: float):
    df = bars.copy().reset_index(drop=True)
    high, low, close = df.high, df.low, df.close
    up, down = high.diff(), -low.diff()
    plus_dm = pd.Series(0.0, index=df.index)
    minus_dm = pd.Series(0.0, index=df.index)
    plus_dm[(up > down) & (up > 0)] = up
    minus_dm[(down > up) & (down > 0)] = down
    prev = close.shift(1)
    tr = pd.concat([(high-low), (high-prev).abs(), (low-prev).abs()], axis=1).max(axis=1)
    atr = wilder(tr, period)
    plus_di = 100*wilder(plus_dm, period)/atr.replace(0, float("nan"))
    minus_di = 100*wilder(minus_dm, period)/atr.replace(0, float("nan"))
    denom = (plus_di+minus_di).replace(0, float("nan"))
    dx = 100*(plus_di-minus_di).abs()/denom
    adx = wilder(dx, period)
    change = close.diff()
    gain, loss = wilder(change.clip(lower=0), period), wilder(-change.clip(upper=0), period)
    rs = gain/loss.replace(0, float("nan"))
    rsi = 100-100/(1+rs)

    signals=[]
    for i in range(1, len(df)-1):
        vals=[adx.iloc[i], plus_di.iloc[i], minus_di.iloc[i],
              plus_di.iloc[i-1], minus_di.iloc[i-1], rsi.iloc[i]]
        if any(pd.isna(v) for v in vals):
            continue
        bull = close.iloc[i] > df.open.iloc[i]
        bear = close.iloc[i] < df.open.iloc[i]
        call = (adx.iloc[i] > threshold and plus_di.iloc[i-1] <= minus_di.iloc[i-1]
                and plus_di.iloc[i] > minus_di.iloc[i] and bull and rsi.iloc[i] > 50)
        put = (adx.iloc[i] > threshold and minus_di.iloc[i-1] <= plus_di.iloc[i-1]
               and minus_di.iloc[i] > plus_di.iloc[i] and bear and rsi.iloc[i] < 50)
        side = "CALL" if call else "PUT" if put else None
        if not side:
            continue
        # Signal at bar i close; hypothetical entry at next bar open, exit at next bar close.
        nxt=df.iloc[i+1]
        direction = 1 if nxt.close > nxt.open else -1 if nxt.close < nxt.open else 0
        win = (side=="CALL" and direction==1) or (side=="PUT" and direction==-1)
        flat = direction==0
        signals.append({
            "signal_time": df.iloc[i].time, "side":side,
            "entry_time":nxt.time, "entry_open":nxt.open, "exit_close":nxt.close,
            "result":"EMPATE" if flat else "GANADA" if win else "PERDIDA",
            "adx":adx.iloc[i], "rsi":rsi.iloc[i],
        })
    trades=pd.DataFrame(signals)
    if trades.empty:
        return trades, {"signals":0,"wins":0,"losses":0,"flats":0,"win_rate_pct":None}
    wins=int((trades.result=="GANADA").sum())
    losses=int((trades.result=="PERDIDA").sum())
    flats=int((trades.result=="EMPATE").sum())
    decided=wins+losses
    return trades, {"signals":len(trades),"wins":wins,"losses":losses,"flats":flats,
                    "win_rate_pct":round(100*wins/decided,2) if decided else None}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--out-dir",default="reports")
    args=p.parse_args()
    out=Path(args.out_dir); out.mkdir(parents=True,exist_ok=True)
    raw=fetch_data()
    if len(raw)<500:
        raise RuntimeError(f"Muestra insuficiente: solo {len(raw)} velas M1.")
    summaries=[]; all_trades=[]
    for tf in TIMEFRAMES:
        bars=aggregate(raw,tf)
        for name,period,threshold in CONFIGS:
            trades,stats=run_backtest(bars,period,threshold)
            summaries.append({"timeframe":f"M{tf}","config":name,"period":period,
                              "adx_min":threshold,"bars":len(bars),**stats})
            if not trades.empty:
                trades.insert(0,"config",name); trades.insert(0,"timeframe",f"M{tf}")
                all_trades.append(trades)
    summary=pd.DataFrame(summaries)
    summary.to_csv(out/"comparacion_resumen.csv",index=False)
    if all_trades:
        pd.concat(all_trades,ignore_index=True).to_csv(out/"operaciones_detalle.csv",index=False)
    else:
        pd.DataFrame(columns=["timeframe","config","signal_time","side","result"]).to_csv(out/"operaciones_detalle.csv",index=False)
    (out/"datos_muestra.txt").write_text(
        f"Símbolo: {SYMBOL}\nProveedor: Twelve Data\nVelas M1 recibidas: {len(raw)}\n"
        f"Desde: {raw.index.min()}\nHasta: {raw.index.max()}\n"
        "Simulación: señal al cierre, entrada en apertura de la vela siguiente, "
        "salida al cierre de esa vela. Empates excluidos del win rate.\n"
        "Nota: muestra histórica limitada; resultados no garantizan rendimiento futuro.\n",
        encoding="utf-8")
    print(summary.to_string(index=False))
if __name__=="__main__":
    main()

#!/usr/bin/env python3
"""REYES Trading M30 research backtest. No broker execution."""
from __future__ import annotations
import argparse, json
from pathlib import Path
import pandas as pd

REQUIRED = {"time", "open", "high", "low", "close"}

def load_and_resample(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    missing = REQUIRED - set(df.columns)
    if missing:
        raise ValueError(f"CSV missing columns: {sorted(missing)}")
    df = df[list(REQUIRED)].copy()
    df["time"] = pd.to_datetime(df["time"], errors="coerce", utc=True)
    for c in ("open", "high", "low", "close"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna().sort_values("time").drop_duplicates("time").set_index("time")
    if df.empty:
        raise ValueError("No valid candles")
    grouped = df.resample("30min", label="left", closed="left")
    bars = grouped.agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"), count=("close", "count"))
    valid = []
    for stamp, chunk in grouped:
        if len(chunk) != 30:
            continue
        diffs = chunk.index.to_series().diff().dropna().dt.total_seconds()
        if len(diffs) == 29 and (diffs == 60).all():
            valid.append(stamp)
    bars = bars.loc[valid].drop(columns="count").reset_index()
    if len(bars) < 250:
        raise ValueError(f"Need at least 250 complete M30 candles after resampling; found {len(bars)}")
    return bars

def indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    delta = out.close.diff()
    gain, loss = delta.clip(lower=0), -delta.clip(upper=0)
    ag = gain.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    al = loss.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    rs = ag / al.replace(0, float("nan"))
    out["rsi14"] = 100 - 100/(1+rs)
    out.loc[(al == 0) & (ag > 0), "rsi14"] = 100
    out.loc[(ag == 0) & (al > 0), "rsi14"] = 0
    out["ema20"] = out.close.ewm(span=20, adjust=False).mean()
    out["ema200"] = out.close.ewm(span=200, adjust=False).mean()
    prev = out.rsi14.shift(1)
    call = (out.close > out.ema200) & (out.close > out.ema20) & (prev <= 50) & (out.rsi14 > 50)
    put = (out.close < out.ema200) & (out.close < out.ema20) & (prev >= 50) & (out.rsi14 < 50)
    out["signal"] = ""
    out.loc[call, "signal"] = "CALL"
    out.loc[put, "signal"] = "PUT"
    return out

def trades_for(df: pd.DataFrame) -> pd.DataFrame:
    rows=[]
    for i in range(len(df)-1):
        side=df.at[i,"signal"]
        if side not in ("CALL","PUT"):
            continue
        nxt=df.iloc[i+1]
        if (nxt.time-df.at[i,"time"]).total_seconds()!=1800:
            continue
        entry=float(nxt.open); exitp=float(nxt.close)
        win=exitp>entry if side=="CALL" else exitp<entry
        rows.append({"signal_time_utc":df.at[i,"time"].isoformat(),"side":side,"entry_time_utc":nxt.time.isoformat(),"entry_open":entry,"expiry_close":exitp,"outcome":"WIN" if win else "LOSS","rsi14":float(df.at[i,"rsi14"]),"ema20":float(df.at[i,"ema20"]),"ema200":float(df.at[i,"ema200"])})
    return pd.DataFrame(rows, columns=["signal_time_utc","side","entry_time_utc","entry_open","expiry_close","outcome","rsi14","ema20","ema200"])

def summary(t):
    n=len(t); w=int((t.outcome=="WIN").sum()) if n else 0
    streak=mx=0
    for x in t.outcome if n else []:
        streak=streak+1 if x=="LOSS" else 0; mx=max(mx,streak)
    return {"trades":n,"wins":w,"losses":n-w,"win_rate_pct":round(w/n*100,2) if n else None,"max_consecutive_losses":mx}

def main():
    p=argparse.ArgumentParser(); p.add_argument("csv"); p.add_argument("--out-dir",default="reports"); a=p.parse_args()
    candles=indicators(load_and_resample(a.csv)); trades=trades_for(candles)
    cut=candles.iloc[int(len(candles)*.70)].time
    ts=pd.to_datetime(trades.signal_time_utc,utc=True) if len(trades) else pd.Series(dtype="datetime64[ns, UTC]")
    train=trades[ts<cut] if len(trades) else trades; test=trades[ts>=cut] if len(trades) else trades
    report={"strategy":"EMA200 trend + EMA20 filter + RSI14 cross of 50","timeframe":"M30 (30-minute candles)","signal":"only after a complete M30 candle closes","entry":"next complete M30 candle open","expiry":"close of that next M30 candle (30 minutes)","complete_m30_candles":len(candles),"data_start_utc":candles.iloc[0].time.isoformat(),"data_end_utc":candles.iloc[-1].time.isoformat(),"chronological_split":"70% train / 30% holdout by candle timestamp","train":summary(train),"holdout":summary(test),"all":summary(trades),"limitations":["Historical results do not predict future performance.","No broker payout, spread, slippage, latency, or execution rejection is modeled.","A flat candle is counted as a loss.","Only complete uninterrupted 30-minute bars are used.","This script does not place trades or send live signals."]}
    out=Path(a.out_dir); out.mkdir(parents=True,exist_ok=True); trades.to_csv(out/"trades_m30.csv",index=False); (out/"backtest_m30.json").write_text(json.dumps(report,indent=2),encoding="utf-8"); print(json.dumps(report,indent=2))
if __name__=="__main__": main()

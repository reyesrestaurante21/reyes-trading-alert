#!/usr/bin/env python3
"""REYES Wyckoff M30 research engine. Requires native provider-supplied 30-minute candles."""
from __future__ import annotations
import argparse, json
from pathlib import Path
import pandas as pd

REQ={"time","open","high","low","close"}

def load_native_m30(path: str) -> pd.DataFrame:
    d=pd.read_csv(path)
    missing=REQ-set(d.columns)
    if missing: raise ValueError(f"Missing columns: {sorted(missing)}")
    d=d.copy()
    d["time"]=pd.to_datetime(d["time"],utc=True,errors="coerce")
    for c in ("open","high","low","close"): d[c]=pd.to_numeric(d[c],errors="coerce")
    if "volume" in d.columns: d["volume"]=pd.to_numeric(d["volume"],errors="coerce")
    d=d.dropna(subset=["time","open","high","low","close"]).sort_values("time").drop_duplicates("time").reset_index(drop=True)
    if d.empty: raise ValueError("No valid candles")
    if not ((d.time.dt.minute.isin([0,30])) & (d.time.dt.second==0)).all():
        raise ValueError("Timestamps must be aligned to native 30-minute boundaries (HH:00 or HH:30 UTC)")
    gaps=d.time.diff().dropna().dt.total_seconds()
    if not gaps.empty and (gaps % 1800 != 0).any(): raise ValueError("Input timestamps are not aligned to 30-minute candle intervals")
    # Do not resample, aggregate, or synthesize M30 bars. Caller must supply native M30 data.
    d["bar_seconds"]=d.time.diff().dt.total_seconds()
    return d

def analyze(d: pd.DataFrame, lookback=20) -> pd.DataFrame:
    x=d.copy()
    x["range"]=x.high-x.low
    x["body"]=abs(x.close-x.open)
    x["prior_support"]=x.low.shift(1).rolling(lookback,min_periods=lookback).min()
    x["prior_resistance"]=x.high.shift(1).rolling(lookback,min_periods=lookback).max()
    x["median_spread"]=x["range"].shift(1).rolling(lookback,min_periods=lookback).median()
    x["atr_proxy"]=x["range"].shift(1).rolling(14,min_periods=14).mean()
    x["close_location"]=(x.close-x.low)/(x.high-x.low).replace(0,float("nan"))
    x["volume_ratio"]=float("nan")
    has_volume="volume" in x.columns and x.volume.notna().sum() >= lookback+1
    if has_volume:
        x["volume_avg"]=x.volume.shift(1).rolling(lookback,min_periods=lookback).mean()
        x["volume_ratio"]=x.volume/x.volume_avg.replace(0,float("nan"))
    else:
        x["volume_avg"]=float("nan")
    # Wyckoff events are mechanical approximations, not subjective chart-reading.
    spring=(x.low < x.prior_support) & (x.close > x.prior_support) & (x.close_location >= .60)
    upthrust=(x.high > x.prior_resistance) & (x.close < x.prior_resistance) & (x.close_location <= .40)
    sos=(x.close > x.prior_resistance) & (x.range >= 1.2*x.median_spread) & (x.close_location >= .75)
    sow=(x.close < x.prior_support) & (x.range >= 1.2*x.median_spread) & (x.close_location <= .25)
    # If volume exists, require relative participation; otherwise mark volume as unavailable.
    if has_volume:
        spring &= x.volume_ratio <= 1.25
        upthrust &= x.volume_ratio <= 1.25
        sos &= x.volume_ratio >= 1.10
        sow &= x.volume_ratio >= 1.10
    x["event"]=""; x.loc[spring,"event"]="SPRING"; x.loc[upthrust,"event"]="UPTHRUST"
    x.loc[sos,"event"]="SOS"; x.loc[sow,"event"]="SOW"
    x["signal"]=""; x.loc[spring|sos,"signal"]="CALL"; x.loc[upthrust|sow,"signal"]="PUT"
    x["volume_status"]="confirmed_with_provider_volume" if has_volume else "unavailable_not_used"
    return x

def build_trades(x):
    rows=[]
    for i in range(len(x)-1):
        side=x.at[i,"signal"]
        if side not in ("CALL","PUT"): continue
        nxt=x.iloc[i+1]
        if (nxt.time-x.at[i,"time"]).total_seconds()!=1800: continue
        entry=float(nxt.open); exitp=float(nxt.close)
        win=exitp>entry if side=="CALL" else exitp<entry
        rows.append({"signal_time_utc":x.at[i,"time"].isoformat(),"event":x.at[i,"event"],"side":side,
          "entry_time_utc":nxt.time.isoformat(),"entry_open":entry,"expiry_close":exitp,
          "outcome":"WIN" if win else "LOSS","volume_status":x.at[i,"volume_status"]})
    return pd.DataFrame(rows,columns=["signal_time_utc","event","side","entry_time_utc","entry_open","expiry_close","outcome","volume_status"])

def stats(t):
    n=len(t); w=int((t.outcome=="WIN").sum()) if n else 0; streak=mx=0
    for z in (t.outcome if n else []):
        streak=streak+1 if z=="LOSS" else 0; mx=max(mx,streak)
    return {"trades":n,"wins":w,"losses":n-w,"win_rate_pct":round(100*w/n,2) if n else None,"max_consecutive_losses":mx}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("csv",help="CSV with native 30-minute OHLC candles; no M1 conversion")
    p.add_argument("--out-dir",default="reports")
    a=p.parse_args()
    candles=analyze(load_native_m30(a.csv)); trades=build_trades(candles)
    split=candles.iloc[int(len(candles)*.70)].time if len(candles)>1 else candles.iloc[0].time
    ts=pd.to_datetime(trades.signal_time_utc,utc=True) if len(trades) else pd.Series(dtype="datetime64[ns, UTC]")
    train=trades[ts<split] if len(trades) else trades; test=trades[ts>=split] if len(trades) else trades
    report={"strategy":"Wyckoff event proxy: Spring/UT/SOS/SOW","timeframe":"native provider-supplied M30","input_rule":"No resampling or conversion from M1; only native 30-minute OHLC candles accepted",
      "signal_rule":"evaluate only after completed M30 close; enter next M30 open; expire at its close",
      "events":{"SPRING":"sweep below prior 20-bar support then close back above, upper 40% of candle","UPTHRUST":"sweep above prior 20-bar resistance then close back below, lower 40%","SOS":"close above prior 20-bar resistance with expanded spread","SOW":"close below prior 20-bar support with expanded spread"},
      "volume":"relative-volume filter is applied only if provider supplies a volume column; otherwise volume is explicitly unavailable",
      "candles":len(candles),"start_utc":candles.iloc[0].time.isoformat(),"end_utc":candles.iloc[-1].time.isoformat(),
      "split":"chronological 70% train / 30% holdout by candle time","train":stats(train),"holdout":stats(test),"all":stats(trades),
      "limitations":["Events are rule-based approximations; manual Wyckoff context is richer.","Forex volume is often tick volume and provider-dependent.","OHLC next-bar simulation omits payout, spread, slippage, latency and execution rejection.","No live alerts or broker orders are sent by this script."]}
    out=Path(a.out_dir); out.mkdir(parents=True,exist_ok=True)
    candles.to_csv(out/"wyckoff_m30_candles_annotated.csv",index=False)
    trades.to_csv(out/"wyckoff_m30_trades.csv",index=False)
    (out/"wyckoff_m30_backtest.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))
if __name__=="__main__": main()

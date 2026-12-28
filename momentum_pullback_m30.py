#!/usr/bin/env python3
"""REYES momentum + pullback M30 research. Native M30 input only."""
from __future__ import annotations
import argparse, json, math
from pathlib import Path
import pandas as pd

REQ={"time","open","high","low","close"}

def load(path):
    d=pd.read_csv(path)
    if REQ-set(d.columns): raise ValueError(f"Missing columns: {sorted(REQ-set(d.columns))}")
    d["time"]=pd.to_datetime(d.time,utc=True,errors="coerce")
    for c in ("open","high","low","close"): d[c]=pd.to_numeric(d[c],errors="coerce")
    d=d.dropna(subset=["time","open","high","low","close"]).sort_values("time").drop_duplicates("time").reset_index(drop=True)
    if d.empty or not ((d.time.dt.minute.isin([0,30])) & (d.time.dt.second==0)).all():
        raise ValueError("Expected provider-native M30 timestamps on HH:00/HH:30 UTC")
    if (d.time.diff().dropna().dt.total_seconds()%1800 != 0).any():
        raise ValueError("Input does not follow native M30 intervals")
    return d

def indicators(d):
    x=d.copy()
    x["ema20"]=x.close.ewm(span=20,adjust=False,min_periods=20).mean()
    x["ema50"]=x.close.ewm(span=50,adjust=False,min_periods=50).mean()
    prev=x.close.shift(1)
    tr=pd.concat([x.high-x.low,(x.high-prev).abs(),(x.low-prev).abs()],axis=1).max(axis=1)
    x["atr14"]=tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    rng=(x.high-x.low).replace(0,float("nan"))
    x["close_pos"]=(x.close-x.low)/rng
    # Build H1 bars only from complete, contiguous pairs of native M30 candles.
    z=x.set_index("time")
    h=z.resample("1h",origin="start_day",label="right",closed="right").agg(
      open=("open","first"),high=("high","max"),low=("low","min"),close=("close","last"),count=("close","count"))
    # A right-closed bin ending on the hour includes :00 but not :30 of that hour;
    # shift labels by 30m to group :00 and :30 candles into their true H1 interval.
    h=z.resample("1h",origin="start_day",offset="30min",label="right",closed="right").agg(
      open=("open","first"),high=("high","max"),low=("low","min"),close=("close","last"),count=("close","count"))
    h=h[h["count"]==2].copy()
    h["ema20"]=h.close.ewm(span=20,adjust=False,min_periods=20).mean()
    h["ema50"]=h.close.ewm(span=50,adjust=False,min_periods=50).mean()
    h["bull"]=(h.close>h.ema20)&(h.ema20>h.ema50)&(h.ema20>h.ema20.shift(2))
    h["bear"]=(h.close<h.ema20)&(h.ema20<h.ema50)&(h.ema20<h.ema20.shift(2))
    # Each H1 value becomes available only at its right-edge timestamp.
    h=h[["bull","bear"]].reset_index().rename(columns={"time":"h1_close_time"})
    x["m30_close_time"]=x.time+pd.Timedelta(minutes=30)
    x=pd.merge_asof(x.sort_values("m30_close_time"),h.sort_values("h1_close_time"),
                    left_on="m30_close_time",right_on="h1_close_time",direction="backward")
    x["bull"]=x.bull.fillna(False); x["bear"]=x.bear.fillna(False)
    # Pullback: price touched/crossed M30 EMA20 in one of the last 3 completed bars.
    touch_low=(x.low<=x.ema20+0.15*x.atr14)
    touch_high=(x.high>=x.ema20-0.15*x.atr14)
    pb_long=touch_low | touch_low.shift(1).fillna(False) | touch_low.shift(2).fillna(False)
    pb_short=touch_high | touch_high.shift(1).fillna(False) | touch_high.shift(2).fillna(False)
    # Momentum confirmation at the signal candle close; no intrabar/future values.
    long=(x.bull & (x.close>x.ema20) & (x.close>x.open) & (x.close>x.high.shift(1)) &
          (x.close_pos>=0.65) & pb_long & (x.atr14>0))
    short=(x.bear & (x.close<x.ema20) & (x.close<x.open) & (x.close<x.low.shift(1)) &
           (x.close_pos<=0.35) & pb_short & (x.atr14>0))
    x["signal"]=""; x.loc[long,"signal"]="CALL"; x.loc[short,"signal"]="PUT"
    return x

def trades(x):
    out=[]; last=-999
    for i in range(len(x)-1):
        side=x.iloc[i].signal
        if side not in ("CALL","PUT") or i-last<2: continue
        nxt=x.iloc[i+1]
        if (nxt.time-x.iloc[i].time).total_seconds()!=1800: continue
        entry=float(nxt.open); exitp=float(nxt.close)
        win=exitp>entry if side=="CALL" else exitp<entry
        out.append({"signal_time_utc":x.iloc[i].time.isoformat(),"side":side,
          "entry_time_utc":nxt.time.isoformat(),"entry_open":entry,"expiry_close":exitp,
          "outcome":"WIN" if win else "LOSS"})
        last=i
    return pd.DataFrame(out,columns=["signal_time_utc","side","entry_time_utc","entry_open","expiry_close","outcome"])

def stats(t):
    n=len(t); w=int((t.outcome=="WIN").sum()) if n else 0
    streak=mx=0
    for v in (t.outcome if n else []):
        streak=streak+1 if v=="LOSS" else 0; mx=max(mx,streak)
    # Wilson 95% confidence interval for observed win probability.
    if n:
        p=w/n; z=1.96; den=1+z*z/n
        center=(p+z*z/(2*n))/den
        half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
        ci=[round(100*(center-half),2),round(100*(center+half),2)]
    else: ci=None
    return {"trades":n,"wins":w,"losses":n-w,"win_rate_pct":round(100*w/n,2) if n else None,
      "wilson_95_ci_pct":ci,"max_consecutive_losses":mx}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("csv"); ap.add_argument("--out-dir",default="reports")
    a=ap.parse_args()
    x=indicators(load(a.csv)); t=trades(x)
    split=x.iloc[int(len(x)*.70)].time
    ts=pd.to_datetime(t.signal_time_utc,utc=True) if len(t) else pd.Series(dtype="datetime64[ns, UTC]")
    train=t[ts<split] if len(t) else t
    test=t[ts>=split] if len(t) else t
    out=Path(a.out_dir); out.mkdir(parents=True,exist_ok=True)
    t.to_csv(out/"momentum_pullback_m30_trades.csv",index=False)
    x.to_csv(out/"momentum_pullback_m30_candles.csv",index=False)
    report={"strategy":"H1 trend + M30 pullback + candle-close momentum confirmation",
      "instrument":"EUR/USD","timeframe":"provider-native M30; H1 trend built only from complete pairs of M30 candles",
      "entry":"Signal after completed M30 close; simulated entry at next M30 open; expiry at next M30 close",
      "filters":{"H1":"EMA20/EMA50 alignment and EMA20 slope over 2 completed H1 bars",
        "M30_pullback":"EMA20 touch within current or previous 2 completed M30 candles (ATR tolerance 0.15)",
        "confirmation":"Close beyond prior candle high/low, candle direction agrees, close location in outer 35%"},
      "split":"Chronological 70% train / 30% holdout by candle time",
      "candles":len(x),"start_utc":x.iloc[0].time.isoformat(),"end_utc":x.iloc[-1].time.isoformat(),
      "train":stats(train),"holdout":stats(test),"all":stats(t),
      "payout_note":"At an illustrative 80% net payout, break-even win rate is 55.56%; replace with actual IQ Option payout.",
      "limitations":["This is a testable rule set, not a confirmed 80% method.",
        "Only completed provider-native M30 bars are used; no M1 resampling.",
        "H1 trend bars are formed from pairs of M30 candles and become available only when complete.",
        "OHLC simulation does not model payout variation, spread, slippage, latency, rejected entries or feed differences.",
        "A 70/30 split is preliminary; a second untouched period and demo forward test are required.",
        "No Telegram alerts or broker orders are enabled."]}
    (out/"momentum_pullback_m30_report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))
if __name__=="__main__": main()

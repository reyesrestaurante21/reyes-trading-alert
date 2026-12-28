#!/usr/bin/env python3
"""REYES Fibonacci retracement M30 research. Native M30 candles only; causal pivots."""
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
        raise ValueError("Input is not aligned to native M30 intervals")
    return d

def analyze(d, left=3, right=3):
    x=d.copy()
    x["ema50"]=x.close.ewm(span=50,adjust=False,min_periods=50).mean()
    prev=x.close.shift(1)
    tr=pd.concat([x.high-x.low,(x.high-prev).abs(),(x.low-prev).abs()],axis=1).max(axis=1)
    x["atr14"]=tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    n=len(x)
    # A pivot at p is only knowable after 'right' later candles have closed.
    pivots=[]
    for i in range(n):
        p=i-right
        if p>=left and p+right<n:
            lo=float(x.low.iloc[p]); hi=float(x.high.iloc[p])
            if lo <= float(x.low.iloc[p-left:p+right+1].min()):
                pivots.append((p,"L",lo))
            if hi >= float(x.high.iloc[p-left:p+right+1].max()):
                pivots.append((p,"H",hi))
        # Resolve the active swing using only pivots confirmed by this close.
        known=[v for v in pivots if v[0]+right<=i]
        # latest alternating pair: low->high for bullish impulse, high->low for bearish
        swing=None
        if len(known)>=2:
            a,b=known[-2],known[-1]
            if a[1]=="L" and b[1]=="H" and b[2]>a[2]:
                swing=("CALL",a[0],a[2],b[0],b[2])
            elif a[1]=="H" and b[1]=="L" and a[2]>b[2]:
                swing=("PUT",a[0],a[2],b[0],b[2])
        x.loc[i,"swing_side"]=swing[0] if swing else ""
        x.loc[i,"swing_start_idx"]=swing[1] if swing else float("nan")
        x.loc[i,"swing_start_price"]=swing[2] if swing else float("nan")
        x.loc[i,"swing_end_idx"]=swing[3] if swing else float("nan")
        x.loc[i,"swing_end_price"]=swing[4] if swing else float("nan")
    # Test three predeclared retracement zones; use close-confirmed rejection.
    for variant,shallow,deep in [("fib_38_2_to_61_8",.382,.618),
                                  ("fib_50_to_61_8",.500,.618),
                                  ("fib_61_8_zone",.600,.650)]:
        sig=[""]*n
        for i in range(1,n):
            side=x.swing_side.iloc[i]
            if side not in ("CALL","PUT"): continue
            a=float(x.swing_start_price.iloc[i]); b=float(x.swing_end_price.iloc[i])
            start=int(x.swing_start_idx.iloc[i]); end=int(x.swing_end_idx.iloc[i])
            if end<=start or i<=end: continue
            size=abs(b-a)
            if not pd.notna(x.atr14.iloc[i]) or size < 2*float(x.atr14.iloc[i]): continue
            # Trend direction filter: EMA50 and its 3-bar slope agree.
            ema=float(x.ema50.iloc[i])
            trend_up=x.close.iloc[i]>ema and ema>x.ema50.iloc[i-3] if i>=3 and pd.notna(x.ema50.iloc[i-3]) else False
            trend_dn=x.close.iloc[i]<ema and ema<x.ema50.iloc[i-3] if i>=3 and pd.notna(x.ema50.iloc[i-3]) else False
            if side=="CALL" and trend_up:
                z1=b-size*deep; z2=b-size*shallow
                touched=x.low.iloc[i]<=z2 and x.high.iloc[i]>=z1
                confirm=x.close.iloc[i]>x.open.iloc[i] and x.close.iloc[i]>x.high.iloc[i-1]
                if touched and confirm: sig[i]="CALL"
            elif side=="PUT" and trend_dn:
                z1=b+size*shallow; z2=b+size*deep
                touched=x.high.iloc[i]>=z1 and x.low.iloc[i]<=z2
                confirm=x.close.iloc[i]<x.open.iloc[i] and x.close.iloc[i]<x.low.iloc[i-1]
                if touched and confirm: sig[i]="PUT"
        x[variant]=sig
    return x

def trades(x,col):
    rows=[]; last=-999
    for i in range(len(x)-1):
        side=x.at[i,col]
        if side not in ("CALL","PUT") or i-last<2: continue
        nxt=x.iloc[i+1]
        if (nxt.time-x.iloc[i].time).total_seconds()!=1800: continue
        entry=float(nxt.open); close=float(nxt.close)
        win=close>entry if side=="CALL" else close<entry
        rows.append({"signal_time_utc":x.iloc[i].time.isoformat(),"side":side,
          "entry_time_utc":nxt.time.isoformat(),"entry_open":entry,"expiry_close":close,
          "outcome":"WIN" if win else "LOSS"})
        last=i
    return pd.DataFrame(rows,columns=["signal_time_utc","side","entry_time_utc","entry_open","expiry_close","outcome"])

def stats(t):
    n=len(t); w=int((t.outcome=="WIN").sum()) if n else 0; streak=mx=0
    for v in (t.outcome if n else []):
        streak=streak+1 if v=="LOSS" else 0; mx=max(mx,streak)
    if n:
        p=w/n; z=1.96; den=1+z*z/n
        center=(p+z*z/(2*n))/den
        half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
        ci=[round(100*(center-half),2),round(100*(center+half),2)]
    else: ci=None
    return {"trades":n,"wins":w,"losses":n-w,"win_rate_pct":round(100*w/n,2) if n else None,
      "wilson_95_ci_pct":ci,"max_consecutive_losses":mx}

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("csv"); ap.add_argument("--out-dir",default="reports"); a=ap.parse_args()
    x=analyze(load(a.csv)); split=x.iloc[int(len(x)*.70)].time
    out=Path(a.out_dir); out.mkdir(parents=True,exist_ok=True)
    variants={"fib_38_2_to_61_8":"fib_38_2_to_61_8","fib_50_to_61_8":"fib_50_to_61_8","fib_61_8_zone":"fib_61_8_zone"}
    result={}
    for name,col in variants.items():
        t=trades(x,col); ts=pd.to_datetime(t.signal_time_utc,utc=True) if len(t) else pd.Series(dtype="datetime64[ns, UTC]")
        train=t[ts<split] if len(t) else t; test=t[ts>=split] if len(t) else t
        result[name]={"train":stats(train),"holdout":stats(test),"all":stats(t)}
        t.to_csv(out/f"{name}_trades.csv",index=False)
    report={"strategy":"Fibonacci retracement + EMA50 trend + rejection confirmation",
      "instrument":"EUR/USD","timeframe":"provider-native M30 only",
      "swing_definition":"3-left/3-right confirmed pivots; pivot becomes usable only after three later M30 candles close",
      "entry":"After a completed M30 rejection candle, simulate entry at next M30 open and expiry at its close",
      "trend_filter":"Close above/below EMA50 and EMA50 slope agrees over 3 completed candles",
      "impulse_filter":"Swing range must be at least 2 x ATR14",
      "variants":result,"split":"Chronological 70% train / 30% holdout by candle time",
      "candles":len(x),"start_utc":x.iloc[0].time.isoformat(),"end_utc":x.iloc[-1].time.isoformat(),
      "payout_note":"At illustrative 80% net payout, break-even is 55.56%; actual payout varies.",
      "limitations":["Fibonacci levels are tested as zones, not guaranteed reversals.",
       "Pivots are delayed until confirmed; no future information is used for signals.",
       "OHLC next-candle simulation omits payout variation, spread, slippage, latency, rejected trades and feed differences.",
       "5000 candles are a limited sample; further independent years and demo forward testing are required.",
       "This is research only; no Telegram alerts or broker orders are enabled."]}
    x.to_csv(out/"fibonacci_m30_candles_annotated.csv",index=False)
    (out/"fibonacci_m30_report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))
if __name__=="__main__": main()

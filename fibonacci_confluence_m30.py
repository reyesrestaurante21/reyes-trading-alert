#!/usr/bin/env python3
"""REYES Fibonacci 50-61.8 + trendline/SR/RSI confluence research.
Native M30 only. Separate experiment; does not alter fibonacci_m30.py baseline.
"""
from __future__ import annotations
import argparse, json, math
from pathlib import Path
import pandas as pd

REQ={"time","open","high","low","close"}

def load(path):
    d=pd.read_csv(path)
    missing=REQ-set(d.columns)
    if missing: raise ValueError(f"Missing columns: {sorted(missing)}")
    d["time"]=pd.to_datetime(d.time,utc=True,errors="coerce")
    for c in ("open","high","low","close"):
        d[c]=pd.to_numeric(d[c],errors="coerce")
    d=d.dropna(subset=["time","open","high","low","close"]).sort_values("time").drop_duplicates("time").reset_index(drop=True)
    if d.empty or not ((d.time.dt.minute.isin([0,30])) & (d.time.dt.second==0)).all():
        raise ValueError("Expected provider-native M30 timestamps on HH:00/HH:30 UTC")
    if (d.time.diff().dropna().dt.total_seconds()%1800 != 0).any():
        raise ValueError("Input is not aligned to native M30 intervals")
    return d

def analyze(d,left=3,right=3):
    x=d.copy(); n=len(x)
    x["ema50"]=x.close.ewm(span=50,adjust=False,min_periods=50).mean()
    prev=x.close.shift(1)
    tr=pd.concat([x.high-x.low,(x.high-prev).abs(),(x.low-prev).abs()],axis=1).max(axis=1)
    x["atr14"]=tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    delta=x.close.diff()
    gain=delta.clip(lower=0).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    loss=(-delta.clip(upper=0)).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    rs=gain/loss.replace(0,float("nan"))
    x["rsi14"]=100-100/(1+rs)
    x.loc[(loss==0)&(gain>0),"rsi14"]=100
    x.loc[(loss==0)&(gain==0),"rsi14"]=50

    pivots=[]
    signals=[""]*n
    audit=[{} for _ in range(n)]
    for i in range(n):
        p=i-right
        if p>=left and p+right<n:
            lo=float(x.low.iloc[p]); hi=float(x.high.iloc[p])
            if lo<=float(x.low.iloc[p-left:p+right+1].min()):
                pivots.append((p,"L",lo))
            if hi>=float(x.high.iloc[p-left:p+right+1].max()):
                pivots.append((p,"H",hi))
        known=[v for v in pivots if v[0]+right<=i]
        lows=[v for v in known if v[1]=="L"]
        highs=[v for v in known if v[1]=="H"]
        # The most recent alternating confirmed pivot pair defines the impulse.
        swing=None
        if len(known)>=2:
            a,b=known[-2],known[-1]
            if a[1]=="L" and b[1]=="H" and b[2]>a[2]:
                swing=("CALL",a,b)
            elif a[1]=="H" and b[1]=="L" and a[2]>b[2]:
                swing=("PUT",a,b)
        if swing is None or i<55: continue
        side,a,b=swing
        if i<=b[0]: continue
        atr=x.atr14.iloc[i]
        ema=x.ema50.iloc[i]
        rsi=x.rsi14.iloc[i]
        if pd.isna(atr) or atr<=0 or pd.isna(ema) or pd.isna(rsi): continue
        size=abs(b[2]-a[2])
        if size < 2*float(atr): continue
        ema_prev=x.ema50.iloc[i-3] if i>=3 else float("nan")
        trend_up=x.close.iloc[i]>ema and pd.notna(ema_prev) and ema>ema_prev
        trend_dn=x.close.iloc[i]<ema and pd.notna(ema_prev) and ema<ema_prev
        # The unchanged baseline zone is 50%-61.8% of the confirmed impulse.
        if side=="CALL":
            zlow=b[2]-size*.618; zhigh=b[2]-size*.500
            trend_ok=trend_up
            rejection=x.close.iloc[i]>x.open.iloc[i] and x.close.iloc[i]>x.high.iloc[i-1]
            rsi_ok=rsi>50 and rsi>x.rsi14.iloc[i-1]
            relevant=lows
            # Rising support line from the latest two confirmed swing lows.
            line_points=lows[-2:]
        else:
            zlow=b[2]+size*.500; zhigh=b[2]+size*.618
            trend_ok=trend_dn
            rejection=x.close.iloc[i]<x.open.iloc[i] and x.close.iloc[i]<x.low.iloc[i-1]
            rsi_ok=rsi<50 and rsi<x.rsi14.iloc[i-1]
            relevant=highs
            line_points=highs[-2:]
        touched=x.low.iloc[i]<=zhigh and x.high.iloc[i]>=zlow
        # S/R must be a previously confirmed pivot within 0.35 ATR of Fib zone.
        tol=.35*float(atr)
        sr_ok=any(v[0]<i and (zlow-tol)<=v[2]<=(zhigh+tol) for v in relevant)
        # Trendline from two confirmed same-side pivots; project only forward.
        line_ok=False; line_value=None
        if len(line_points)>=2:
            q1,q2=line_points[-2],line_points[-1]
            if q2[0]>q1[0]:
                slope=(q2[2]-q1[2])/(q2[0]-q1[0])
                line_value=q2[2]+slope*(i-q2[0])
                correct_slope=slope>0 if side=="CALL" else slope<0
                line_ok=correct_slope and abs(float(x.close.iloc[i])-line_value)<=tol
        if touched and trend_ok and rejection and sr_ok and line_ok and rsi_ok:
            signals[i]=side
        audit[i]={"fib_touched":bool(touched),"ema_trend_ok":bool(trend_ok),
          "rejection_ok":bool(rejection),"support_resistance_ok":bool(sr_ok),
          "trendline_ok":bool(line_ok),"rsi_ok":bool(rsi_ok),
          "rsi14":round(float(rsi),3),"trendline_price":round(float(line_value),6) if line_value is not None else None}
    x["fib_confluence_signal"]=signals
    x["confluence_checks"]=[json.dumps(v,ensure_ascii=False) for v in audit]
    return x

def trades(x):
    rows=[]; last=-999
    for i in range(len(x)-1):
        side=x.at[i,"fib_confluence_signal"]
        if side not in ("CALL","PUT") or i-last<2: continue
        nxt=x.iloc[i+1]
        if (nxt.time-x.iloc[i].time).total_seconds()!=1800: continue
        entry=float(nxt.open); close=float(nxt.close)
        win=close>entry if side=="CALL" else close<entry
        rows.append({"signal_time_utc":x.iloc[i].time.isoformat(),"side":side,
          "entry_time_utc":nxt.time.isoformat(),"entry_open":entry,"expiry_close":close,
          "outcome":"WIN" if win else "LOSS","rsi14":float(x.at[i,"rsi14"])})
        last=i
    return pd.DataFrame(rows,columns=["signal_time_utc","side","entry_time_utc","entry_open","expiry_close","outcome","rsi14"])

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
    t=trades(x); ts=pd.to_datetime(t.signal_time_utc,utc=True) if len(t) else pd.Series(dtype="datetime64[ns, UTC]")
    train=t[ts<split] if len(t) else t; test=t[ts>=split] if len(t) else t
    out=Path(a.out_dir); out.mkdir(parents=True,exist_ok=True)
    t.to_csv(out/"fibonacci_confluence_m30_trades.csv",index=False)
    x.to_csv(out/"fibonacci_confluence_m30_candles.csv",index=False)
    report={"strategy":"Unchanged Fibonacci 50%-61.8% + EMA50 + confirmed trendline + pivot support/resistance + RSI14",
      "instrument":"EUR/USD","timeframe":"provider-native M30 only",
      "rules":{"fibonacci":"Original 50%-61.8% retracement zone; unchanged swing and impulse rules",
      "trendline":"Last two already-confirmed same-side pivots; positive slope for CALL, negative for PUT; close within 0.35 ATR",
      "support_resistance":"Previously confirmed pivot low for CALL or pivot high for PUT within Fib zone +/- 0.35 ATR",
      "rsi":"Wilder RSI14 above 50 and rising for CALL; below 50 and falling for PUT",
      "other":"EMA50 and 3-bar slope, 2x ATR impulse, close-confirmed rejection candle; next M30 open to next M30 close"},
      "train":stats(train),"holdout":stats(test),"all":stats(t),
      "split":"Chronological 70% train / 30% holdout by candle time",
      "candles":len(x),"start_utc":x.iloc[0].time.isoformat(),"end_utc":x.iloc[-1].time.isoformat(),
      "limitations":["This is a separate experimental filter; fibonacci_m30.py baseline remains unchanged.",
      "The earlier 10-trade 70% holdout result has already been observed; this same period is exploratory, not a fresh blind test.",
      "Confirmed pivots are only used after three later M30 candles close; no future data in signals.",
      "OHLC simulation excludes changing payout, spread, slippage, latency and broker/feed differences.",
      "No Telegram alerts or broker orders are enabled. Do not use with real money."]}
    (out/"fibonacci_confluence_m30_report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))
if __name__=="__main__": main()

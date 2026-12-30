#!/usr/bin/env python3
import argparse, math
from pathlib import Path
import pandas as pd

TZ="America/Guayaquil"

def prepare(d):
    x=d.copy()
    x["time"]=pd.to_datetime(x["timestamp"],unit="ms",utc=True,errors="coerce")
    for c in ["open","high","low","close"]: x[c]=pd.to_numeric(x[c],errors="coerce")
    x=x.dropna(subset=["time","open","high","low","close"]).sort_values("time").drop_duplicates("time").reset_index(drop=True)
    prev=x.close.shift()
    tr=pd.concat([x.high-x.low,(x.high-prev).abs(),(x.low-prev).abs()],axis=1).max(axis=1)
    x["atr"]=tr.rolling(14,min_periods=14).mean()
    x["body"]=(x.close-x.open).abs()
    x["bull"]=x.close>x.open
    x["bear"]=x.close<x.open
    x["ema20"]=x.close.ewm(span=20,adjust=False,min_periods=20).mean()
    x["ema50"]=x.close.ewm(span=50,adjust=False,min_periods=50).mean()
    # M5 trend built from completed five-minute candles; forward-filled only after close.
    m=(x.set_index("time")[["open","high","low","close"]]
       .resample("5min",label="right",closed="left",origin="start_day")
       .agg({"open":"first","high":"max","low":"min","close":"last"}).dropna().reset_index())
    m["e20"]=m.close.ewm(span=20,adjust=False,min_periods=20).mean()
    m["e50"]=m.close.ewm(span=50,adjust=False,min_periods=50).mean()
    m["trend"]=0
    m.loc[(m.e20>m.e50)&(m.e20>m.e20.shift()),"trend"]=1
    m.loc[(m.e20<m.e50)&(m.e20<m.e20.shift()),"trend"]=-1
    x=x.merge(m[["time","trend"]].rename(columns={"trend":"m5_trend"}),on="time",how="left")
    x["m5_trend"]=x.m5_trend.ffill()
    return x

def signal_rows(x):
    rows=[]
    n=len(x)
    for i in range(20,n-1):
        if x.time.iloc[i+1]-x.time.iloc[i] != pd.Timedelta(minutes=1): continue
        a=x.iloc[i]
        atr=a.atr
        if not pd.notna(atr) or atr<=0: continue
        # Pattern 1: three-bar continuation; monotonic closes, same-color candles, bodies meaningful but not oversized.
        b1,b2,b3=x.iloc[i-2],x.iloc[i-1],a
        three_call=(b1.bull and b2.bull and b3.bull and b2.close>b1.close and b3.close>b2.close
                    and min(b1.body,b2.body,b3.body)>=0.20*atr and max(b1.body,b2.body,b3.body)<=1.5*atr)
        three_put=(b1.bear and b2.bear and b3.bear and b2.close<b1.close and b3.close<b2.close
                   and min(b1.body,b2.body,b3.body)>=0.20*atr and max(b1.body,b2.body,b3.body)<=1.5*atr)
        # Pattern 2: strong impulse, modest one-bar counter pullback, then close beyond impulse extreme.
        p1,p2,p3=x.iloc[i-2],x.iloc[i-1],a
        impulse_call=(p1.bull and p1.body>=1.0*atr and p2.bear and (p1.close-p2.close)<=0.55*p1.body
                      and p3.bull and p3.close>p1.high and p3.body>=0.25*atr)
        impulse_put=(p1.bear and p1.body>=1.0*atr and p2.bull and (p2.close-p1.close)<=0.55*p1.body
                     and p3.bear and p3.close<p1.low and p3.body>=0.25*atr)
        # Pattern 3: 3-bar narrow consolidation, then strong close beyond its range.
        prior=x.iloc[i-3:i]
        rng=prior.high.max()-prior.low.min()
        consol_call=(rng<=1.5*atr and a.bull and a.close>prior.high.max() and a.body>=0.55*atr)
        consol_put=(rng<=1.5*atr and a.bear and a.close<prior.low.min() and a.body>=0.55*atr)
        for name,call,put in [("THREE_CANDLE",three_call,three_put),("IMPULSE_PULLBACK",impulse_call,impulse_put),("CONSOLIDATION_BREAK",consol_call,consol_put)]:
            side="CALL" if call else "PUT" if put else None
            if side:
                # Emit both raw-candle and trend-aligned variants; no future bar is used.
                for variant,ok in [("RAW",True),("M5_TREND",int(a.m5_trend)==(1 if side=="CALL" else -1))]:
                    if not ok: continue
                    en=float(x.open.iloc[i+1]); ex=float(x.close.iloc[i+1])
                    outcome="WIN" if (side=="CALL" and ex>en) or (side=="PUT" and ex<en) else "LOSS" if ex!=en else "TIE"
                    t=x.time.iloc[i+1].tz_convert(TZ)
                    rows.append({"pattern":name,"filter":variant,"entry_time_ecuador":t.strftime("%Y-%m-%d %H:%M:%S"),
                                 "month":t.strftime("%Y-%m"),"hour":t.hour,"side":side,
                                 "entry":en,"exit":ex,"outcome":outcome})
    return pd.DataFrame(rows)

def stats(z):
    n=len(z); w=int((z.outcome=="WIN").sum()); l=int((z.outcome=="LOSS").sum()); t=int((z.outcome=="TIE").sum())
    return n,w,l,t,(100*w/(w+l) if w+l else float("nan"))

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--csv",required=True); ap.add_argument("--outdir",default="continuation-results"); a=ap.parse_args()
    raw=pd.read_csv(a.csv); x=prepare(raw); tr=signal_rows(x)
    out=Path(a.outdir); out.mkdir(parents=True,exist_ok=True); tr.to_csv(out/"reyes_candle_continuation_trades.csv",index=False)
    lines=["# REYES CANDLE CONTINUATION — EUR/USD M1","",
      f"Data UTC: {x.time.min()} to {x.time.max()}","",
      f"Bars: {len(x)}; minute gaps: {(x.time.diff().dropna()!=pd.Timedelta(minutes=1)).sum()}",
      "Entry: next M1 open; expiry/exit: next M1 close. Ties excluded from win-rate.",
      "Patterns: three same-color progressive-close candles; impulse + shallow pullback + renewed breakout; 3-bar tight consolidation + breakout.",
      "M5_TREND is a separately reported filter using completed M5 EMA20/EMA50 direction and EMA20 slope. No future M5 values are used.",
      "All signals are independent pattern events; overlapping signals are retained. Dukascopy BID bars exclude broker spread/slippage.",""]
    for (pat,flt),z in tr.groupby(["pattern","filter"],sort=True):
        n,w,l,t,r=stats(z); lines.append(f"## {pat} / {flt}\nSignals {n}; {w}W/{l}L/{t}T; win rate ex-ties {r:.2f}%")
        if not z.empty:
            for period,g in z.groupby(z.month.str.slice(0,7)):
                nn,ww,ll,tt,rr=stats(g); lines.append(f"- {period}: {nn} signals; {ww}W/{ll}L/{tt}T; {rr:.2f}%")
            cutoff=(x.time.max()-pd.DateOffset(months=2)).tz_convert(TZ).strftime("%Y-%m")
            hold=z[z.month>=cutoff]; nn,ww,ll,tt,rr=stats(hold)
            lines.append(f"- Final two months from {cutoff}: {nn} signals; {ww}W/{ll}L/{tt}T; {rr:.2f}%")
    lines += ["","## Important limitations","This is a research backtest, not a forecast. No strategy is selected for live use based on the same holdout used to compare it. Costs, latency, spread, slippage and executable broker quotes are not modeled."]
    (out/"REYES_CANDLE_CONTINUATION_REPORT.md").write_text("\n".join(lines)+"\n")
    print("\n".join(lines))
if __name__=="__main__": main()

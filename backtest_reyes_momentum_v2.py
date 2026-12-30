#!/usr/bin/env python3
import argparse
from pathlib import Path
import pandas as pd
from reyes_momentum_v2 import build_features,TZ

def stats(z):
    n=len(z); w=int((z.outcome=="WIN").sum()); l=int((z.outcome=="LOSS").sum()); t=int((z.outcome=="TIE").sum())
    return n,w,l,t,(100*w/(w+l) if w+l else 0.0)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--csv",required=True)
    ap.add_argument("--outdir",default="momentum-v2-results")
    a=ap.parse_args()
    d=pd.read_csv(a.csv)
    d["time"]=pd.to_datetime(d["timestamp"],unit="ms",utc=True,errors="coerce")
    for c in ["open","high","low","close"]: d[c]=pd.to_numeric(d[c],errors="coerce")
    d=d.dropna(subset=["time","open","high","low","close"]).sort_values("time").drop_duplicates("time").reset_index(drop=True)
    f=build_features(d); rows=[]
    for i in range(len(f)-1):
        s=f.side.iloc[i]
        if s not in ("CALL","PUT") or f.time.iloc[i+1]-f.time.iloc[i]!=pd.Timedelta(minutes=1): continue
        en=float(f.open.iloc[i+1]); ex=float(f.close.iloc[i+1])
        outcome="WIN" if (s=="CALL" and ex>en) or (s=="PUT" and ex<en) else "LOSS" if ex!=en else "TIE"
        t=f.time.iloc[i+1].tz_convert(TZ)
        rows.append({"entry_time_ecuador":t.strftime("%Y-%m-%d %H:%M:%S"),"month":t.strftime("%Y-%m"),
          "hour":t.hour,"side":s,"m15_trend":int(f.m15_trend.iloc[i]),"m5_trend":int(f.m5_trend.iloc[i]),
          "chop":f.chop.iloc[i],"donchian_high":f.donchian_high.iloc[i],"donchian_low":f.donchian_low.iloc[i],
          "entry":en,"exit":ex,"outcome":outcome})
    tr=pd.DataFrame(rows); out=Path(a.outdir); out.mkdir(parents=True,exist_ok=True)
    tr.to_csv(out/"reyes_momentum_v2_trades.csv",index=False)
    n,w,l,t,wr=stats(tr)
    lines=["# REYES MOMENTUM 2.0 — EUR/USD M1 six-month backtest",
      f"Data UTC: {d.time.min()} to {d.time.max()}",
      f"Bars: {len(d)}; minute gaps: {(d.time.diff().dropna()!=pd.Timedelta(minutes=1)).sum()}",
      "Rules: M15 EMA20/50 direction + slope; M5 Supertrend(10,3); M1 Donchian(20) breakout; M1 Choppiness(14) < 61.8.",
      "M1 timestamps treated as candle OPEN; higher timeframe bars use completed intervals only and are forward-filled from their close time.",
      "Entry: next M1 open; exit: same candle close; Ecuador timezone.",
      f"Signals {n}; wins {w}; losses {l}; ties {t}; win rate ex-ties {wr:.2f}%"]
    for label,z in [("CALL",tr[tr.side=="CALL"]),("PUT",tr[tr.side=="PUT"])]:
        nn,ww,ll,tt,rr=stats(z); lines.append(f"{label}: {nn} signals; {ww}W/{ll}L/{tt}T; {rr:.2f}%")
    lines.append("## By month")
    if not tr.empty:
        for m,z in tr.groupby("month"):
            nn,ww,ll,tt,rr=stats(z); lines.append(f"{m}: {nn} signals; {ww}W/{ll}L/{tt}T; {rr:.2f}%")
        lines.append("## By Ecuador hour")
        for h,z in tr.groupby("hour"):
            nn,ww,ll,tt,rr=stats(z); lines.append(f"{h:02d}:00 {nn} signals; {ww}W/{ll}L/{tt}T; {rr:.2f}%")
    # Chronological holdout: first 4 months development, final 2 months out-of-sample.
    if not tr.empty:
        cutoff=(d.time.max()-pd.DateOffset(months=2)).tz_convert(TZ).strftime("%Y-%m")
        hold=tr[tr.month>=cutoff]
        nn,ww,ll,tt,rr=stats(hold)
        lines += ["## Final two months (chronological holdout)",f"From {cutoff}: {nn} signals; {ww}W/{ll}L/{tt}T; {rr:.2f}%"]
    lines += ["## Limitations","Dukascopy BID data excludes spread, slippage, latency, commissions and broker execution. Technical filters are not a probability guarantee."]
    (out/"REYES_MOMENTUM_V2_BACKTEST.md").write_text("\n".join(lines)+"\n")
    print("\n".join(lines))
if __name__=="__main__": main()

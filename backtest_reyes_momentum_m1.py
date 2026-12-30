#!/usr/bin/env python3
import argparse
from pathlib import Path
import pandas as pd
from reyes_momentum_m1 import features,TZ
def main():
 ap=argparse.ArgumentParser(); ap.add_argument("--csv",required=True); ap.add_argument("--outdir",default="momentum-results"); a=ap.parse_args()
 d=pd.read_csv(a.csv); d["time"]=pd.to_datetime(d["timestamp"],unit="ms",utc=True,errors="coerce")
 for c in ["open","high","low","close"]: d[c]=pd.to_numeric(d[c],errors="coerce")
 d=d.dropna(subset=["time","open","high","low","close"]).sort_values("time").drop_duplicates("time").reset_index(drop=True)
 f=features(d); rows=[]
 for i in range(len(f)-1):
  s=f.side.iloc[i]
  if s not in ("CALL","PUT") or f.time.iloc[i+1]-f.time.iloc[i]!=pd.Timedelta(minutes=1): continue
  en=float(f.open.iloc[i+1]); ex=float(f.close.iloc[i+1])
  out="WIN" if (s=="CALL" and ex>en) or (s=="PUT" and ex<en) else "LOSS" if ex!=en else "TIE"
  t=f.time.iloc[i+1].tz_convert(TZ)
  rows.append({"entry_time_ecuador":t.strftime("%Y-%m-%d %H:%M:%S"),"month":t.strftime("%Y-%m"),"hour":t.hour,"side":s,"score":f.score.iloc[i],"call_score":f.call_score.iloc[i],"put_score":f.put_score.iloc[i],"adx":f.adx.iloc[i],"rsi":f.rsi.iloc[i],"roc":f.roc.iloc[i],"outcome":out,"entry":en,"exit":ex})
 tr=pd.DataFrame(rows); out=Path(a.outdir); out.mkdir(parents=True,exist_ok=True); tr.to_csv(out/"reyes_momentum_m1_trades.csv",index=False)
 def stat(z):
  n=len(z); w=int((z.outcome=="WIN").sum()) if n else 0; l=int((z.outcome=="LOSS").sum()) if n else 0; e=int((z.outcome=="TIE").sum()) if n else 0
  return n,w,l,e,(100*w/(w+l) if w+l else 0)
 n,w,l,e,wr=stat(tr); lines=["# REYES MOMENTUM M1 — EUR/USD six-month backtest",f"Data UTC: {d.time.min()} to {d.time.max()}",f"Bars: {len(d)}; minute gaps: {(d.time.diff().dropna()!=pd.Timedelta(minutes=1)).sum()}", "Score >=65 and directional margin >=10; M5/M15 completed bars only.","Entry: next M1 open; exit: same candle close; Ecuador timezone.",f"Signals {n}; wins {w}; losses {l}; ties {e}; win rate ex-ties {wr:.2f}%"]
 for label,z in [("CALL",tr[tr.side=="CALL"]),("PUT",tr[tr.side=="PUT"]),("65-79",tr[(tr.score>=65)&(tr.score<80)]),("80-100",tr[tr.score>=80])]:
  nn,ww,ll,ee,rr=stat(z); lines.append(f"{label}: {nn} signals; {ww}W/{ll}L/{ee}T; {rr:.2f}%")
 lines.append("## By Ecuador hour")
 if not tr.empty:
  for h,z in tr.groupby("hour"):
   nn,ww,ll,ee,rr=stat(z); lines.append(f"{h:02d}:00 {nn} signals; {ww}W/{ll}L/{ee}T; {rr:.2f}%")
 lines += ["## Limitations","Score is technical alignment, not win probability. BID prices omit spread, slippage, latency, commissions and broker execution."]
 (out/"REYES_MOMENTUM_M1_BACKTEST.md").write_text("\n".join(lines)+"\n")
 print("\n".join(lines))
if __name__=="__main__": main()

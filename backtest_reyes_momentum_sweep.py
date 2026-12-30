#!/usr/bin/env python3
import argparse, math
from pathlib import Path
import pandas as pd
TZ="America/Guayaquil"
EMA_PAIRS=[(10,30),(20,50),(20,60)]
ATR_PERIODS=[7,10,14]; ST_MULTS=[2.,3.,4.]
DONCHIAN=[10,15,20,30]; CHOP_LIMITS=[55.,58.,61.8,65.]
def ema(s,n): return s.ewm(span=n,adjust=False,min_periods=n).mean()
def trange(x):
 p=x.close.shift()
 return pd.concat([x.high-x.low,(x.high-p).abs(),(x.low-p).abs()],axis=1).max(axis=1)
def resample(x,n):
 return x.set_index("time")[["open","high","low","close"]].resample(f"{n}min",label="right",closed="left",origin="start_day").agg({"open":"first","high":"max","low":"min","close":"last"}).dropna().reset_index()
def st_dir(x,n,m):
 tr=trange(x); atr=tr.ewm(alpha=1/n,adjust=False,min_periods=n).mean()
 mid=(x.high+x.low)/2; up=mid+m*atr; lo=mid-m*atr
 fu=up.to_numpy(copy=True); fl=lo.to_numpy(copy=True); c=x.close.to_numpy(); prev=x.close.shift().to_numpy()
 out=[0]*len(x)
 for i in range(len(x)):
  if pd.isna(atr.iloc[i]): continue
  if i==0 or out[i-1]==0: out[i]=1; continue
  fu[i]=up.iloc[i] if (up.iloc[i]<fu[i-1] or prev[i]>fu[i-1]) else fu[i-1]
  fl[i]=lo.iloc[i] if (lo.iloc[i]>fl[i-1] or prev[i]<fl[i-1]) else fl[i-1]
  out[i]=(-1 if c[i]<fl[i] else 1) if out[i-1]==1 else (1 if c[i]>fu[i] else -1)
 return pd.Series(out,index=x.index,dtype=float)
def rate(o):
 w=int((o=="WIN").sum()); l=int((o=="LOSS").sum()); t=int((o=="TIE").sum())
 return len(o),w,l,t,(100*w/(w+l) if w+l else float("nan"))
def main():
 ap=argparse.ArgumentParser(); ap.add_argument("--csv",required=True); ap.add_argument("--outdir",default="momentum-sweep-results"); a=ap.parse_args()
 d=pd.read_csv(a.csv); d["time"]=pd.to_datetime(d.timestamp,unit="ms",utc=True,errors="coerce")
 for c in ["open","high","low","close"]: d[c]=pd.to_numeric(d[c],errors="coerce")
 d=d.dropna(subset=["time","open","high","low","close"]).sort_values("time").drop_duplicates("time").reset_index(drop=True)
 m5=resample(d,5); m15=resample(d,15)
 base=pd.DataFrame({"time":d.time})
 def align(v,ht):
  return pd.merge_asof(base,pd.DataFrame({"time":ht.time,"v":v}),on="time",direction="backward").v.to_numpy()
 stcache={(n,m):align(st_dir(m5,n,m),m5) for n in ATR_PERIODS for m in ST_MULTS}
 mtcache={}
 for f,s in EMA_PAIRS:
  ef=ema(m15.close,f); es=ema(m15.close,s); t=pd.Series(0,index=m15.index,dtype="int8")
  t.loc[(ef>es)&(ef>ef.shift())]=1; t.loc[(ef<es)&(ef<ef.shift())]=-1
  mtcache[(f,s)]=align(t,m15)
 tr=trange(d); trs=tr.rolling(14,min_periods=14).sum()
 span=d.high.rolling(14,min_periods=14).max()-d.low.rolling(14,min_periods=14).min()
 chop=100*(trs/span.replace(0,float("nan"))).map(lambda v:math.log10(v) if pd.notna(v) and v>0 else float("nan"))/math.log10(14)
 e20=ema(d.close,20).to_numpy(); c=d.close.to_numpy()
 highs={n:d.high.shift(1).rolling(n,min_periods=n).max().to_numpy() for n in DONCHIAN}
 lows={n:d.low.shift(1).rolling(n,min_periods=n).min().to_numpy() for n in DONCHIAN}
 no=d.open.shift(-1).to_numpy(); nc=d.close.shift(-1).to_numpy()
 contiguous=(d.time.shift(-1)-d.time).eq(pd.Timedelta(minutes=1)).to_numpy()
 local=d.time.dt.tz_convert(TZ); months=local.dt.strftime("%Y-%m").to_numpy()
 results=[]
 for pair in EMA_PAIRS:
  mt=mtcache[pair]
  for n in ATR_PERIODS:
   for mult in ST_MULTS:
    st=stcache[(n,mult)]
    for dn in DONCHIAN:
     hi,lo=highs[dn],lows[dn]
     for limit in CHOP_LIMITS:
      ch=chop.to_numpy()
      call=(mt==1)&(st==1)&(c>hi)&(c>e20)&(ch<limit)
      put=(mt==-1)&(st==-1)&(c<lo)&(c<e20)&(ch<limit)
      ix=((call|put)&contiguous&(~pd.isna(no))&(~pd.isna(nc))).nonzero()[0]
      side=call[ix]; win=((side)&(nc[ix]>no[ix]))|((~side)&(nc[ix]<no[ix]))
      tie=nc[ix]==no[ix]; outs=pd.Series(["TIE" if t else ("WIN" if w else "LOSS") for w,t in zip(win,tie)])
      mm=months[ix+1]; dev=outs[mm.astype(str).__eq__("2026-07")|mm.astype(str).__eq__("2026-08")|mm.astype(str).__eq__("2026-09")]
      hold=outs[mm.astype(str).__eq__("2026-10")|mm.astype(str).__eq__("2026-11")|mm.astype(str).__eq__("2026-12")]
      ds=rate(dev); hs=rate(hold); alls=rate(outs)
      results.append({"ema_fast":pair[0],"ema_slow":pair[1],"st_atr":n,"st_mult":mult,"donchian":dn,"chop_max":limit,
       "all_signals":alls[0],"all_win_pct":round(alls[4],2),"dev_signals":ds[0],"dev_wins":ds[1],"dev_losses":ds[2],"dev_ties":ds[3],"dev_win_pct":round(ds[4],2),
       "holdout_signals":hs[0],"holdout_wins":hs[1],"holdout_losses":hs[2],"holdout_ties":hs[3],"holdout_win_pct":round(hs[4],2)})
 res=pd.DataFrame(results).sort_values(["dev_win_pct","dev_signals"],ascending=[False,False])
 out=Path(a.outdir); out.mkdir(parents=True,exist_ok=True); res.to_csv(out/"reyes_momentum_parameter_sweep.csv",index=False)
 elig=res[res.dev_signals>=250]; top=elig.head(20); best=top.iloc[0] if len(top) else res.iloc[0]
 lines=["# REYES MOMENTUM — Parameter sweep EUR/USD M1","",f"Bars: {len(d)} | M5 bars: {len(m5)} | M15 bars: {len(m15)}",
 "Grid: 3 EMA pairs × 9 Supertrend settings × 4 Donchian lengths × 4 Choppiness limits = 432 configurations.",
 "Development: July–September 2026. Holdout: October–December 2026. Ranked only by development win rate; minimum 250 development trades.",
 "Entry next M1 open; exit same M1 close; ties excluded from win-rate denominator. Dukascopy BID; no spread/slippage/broker execution.","",
 "## Top 20 by development","| EMA | ST ATR×mult | Donchian | Chop max | Dev n | Dev WR | Holdout n | Holdout WR |","|---|---:|---:|---:|---:|---:|---:|---:|"]
 for _,r in top.iterrows():
  lines.append(f"| {int(r.ema_fast)}/{int(r.ema_slow)} | {int(r.st_atr)}×{r.st_mult:g} | {int(r.donchian)} | {r.chop_max:g} | {int(r.dev_signals)} | {r.dev_win_pct:.2f}% | {int(r.holdout_signals)} | {r.holdout_win_pct:.2f}% |")
 lines += ["","## Selection (development only)",f"EMA {int(best.ema_fast)}/{int(best.ema_slow)}; Supertrend ATR {int(best.st_atr)} × {best.st_mult:g}; Donchian {int(best.donchian)}; Choppiness < {best.chop_max:g}.",
 f"Development: {int(best.dev_signals)} trades, {best.dev_win_pct:.2f}%.",f"Holdout: {int(best.holdout_signals)} trades, {best.holdout_win_pct:.2f}%.",
 "","Baseline MOMENTUM 2.0 holdout from October: 3,319 signals, 50.08%.",
 "Multiple comparisons create overfitting risk. Do not deploy unless holdout and a later untouched period both confirm an improvement."]
 (out/"REYES_MOMENTUM_PARAMETER_SWEEP.md").write_text("\n".join(lines)+"\n")
 print("\n".join(lines))
if __name__=="__main__": main()

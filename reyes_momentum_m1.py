import pandas as pd
TZ="America/Guayaquil"
P=14
def w(s): return s.ewm(alpha=1/P,adjust=False,min_periods=P).mean()
def ind(d):
 x=d.copy(); h,l,c=x.high,x.low,x.close
 u,dm=h.diff(),-l.diff(); a=pd.Series(0.,index=x.index); b=a.copy()
 a[(u>dm)&(u>0)]=u; b[(dm>u)&(dm>0)]=dm
 pc=c.shift(); tr=pd.concat([h-l,(h-pc).abs(),(l-pc).abs()],axis=1).max(axis=1); atr=w(tr)
 pdi=100*w(a)/atr.replace(0,float("nan")); mdi=100*w(b)/atr.replace(0,float("nan"))
 adx=w(100*(pdi-mdi).abs()/(pdi+mdi).replace(0,float("nan")))
 ch=c.diff(); ag=w(ch.clip(lower=0)); al=w(-ch.clip(upper=0))
 rsi=100-100/(1+ag/al.replace(0,float("nan"))); rsi[(al==0)&(ag>0)]=100
 x["ema9"]=c.ewm(span=9,adjust=False,min_periods=9).mean(); x["ema21"]=c.ewm(span=21,adjust=False,min_periods=21).mean()
 x["rsi"]=rsi; x["pdi"]=pdi; x["mdi"]=mdi; x["adx"]=adx; x["atr"]=atr; x["roc"]=(c/c.shift(5)-1)*10000
 return x
def tf(d,n,p):
 z=d.set_index("time")[["open","high","low","close"]].resample(f"{n}min",label="right",closed="right",origin="start_day").agg({"open":"first","high":"max","low":"min","close":"last"}).dropna().reset_index()
 z=ind(z)[["time","ema9","ema21"]].rename(columns={"ema9":p+"_ema9","ema21":p+"_ema21"})
 return z
def features(d):
 x=ind(d).merge(tf(d,5,"m5"),on="time",how="left").merge(tf(d,15,"m15"),on="time",how="left")
 x["call_score"]=0.; x["put_score"]=0.
 rules=[(x.m15_ema9>x.m15_ema21,x.m15_ema9<x.m15_ema21,15),
 (x.m5_ema9>x.m5_ema21,x.m5_ema9<x.m5_ema21,20),(x.ema9>x.ema21,x.ema9<x.ema21,15),
 (x.rsi>52,x.rsi<48,10),(x.pdi>x.mdi,x.mdi>x.pdi,10),(x.adx>=18,x.adx>=18,10),
 (x.roc>0,x.roc<0,10),(x.close>x.open,x.close<x.open,5),(x.atr>0,x.atr>0,5)]
 for ca,pu,pts in rules:
  x.loc[ca.fillna(False),"call_score"]+=pts; x.loc[pu.fillna(False),"put_score"]+=pts
 x["score"]=x[["call_score","put_score"]].max(axis=1); x["side"]=""
 x.loc[(x.call_score>=65)&(x.call_score-x.put_score>=10),"side"]="CALL"
 x.loc[(x.put_score>=65)&(x.put_score-x.call_score>=10),"side"]="PUT"
 return x

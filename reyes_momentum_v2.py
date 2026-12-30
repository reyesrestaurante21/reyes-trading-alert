import pandas as pd

TZ = "America/Guayaquil"

def ema(s, span):
    return s.ewm(span=span, adjust=False, min_periods=span).mean()

def indicators(d):
    x=d.copy()
    h,l,c=x.high,x.low,x.close
    prev=c.shift(1)
    tr=pd.concat([(h-l),(h-prev).abs(),(l-prev).abs()],axis=1).max(axis=1)
    atr=tr.ewm(alpha=1/10,adjust=False,min_periods=10).mean()
    x["atr"]=atr
    # Wilder-style Supertrend (10, 3), calculated sequentially.
    mid=(h+l)/2
    upper=mid+3*atr
    lower=mid-3*atr
    final_u=upper.copy(); final_l=lower.copy()
    st=pd.Series(index=x.index,dtype=float)
    direction=pd.Series(index=x.index,dtype=int)
    for i in range(len(x)):
        if pd.isna(atr.iloc[i]):
            continue
        if i==0 or pd.isna(st.iloc[i-1]):
            direction.iloc[i]=1
            st.iloc[i]=lower.iloc[i]
            continue
        pu=final_u.iloc[i-1]; pl=final_l.iloc[i-1]
        final_u.iloc[i]=upper.iloc[i] if (upper.iloc[i]<pu or prev.iloc[i]>pu) else pu
        final_l.iloc[i]=lower.iloc[i] if (lower.iloc[i]>pl or prev.iloc[i]<pl) else pl
        old=int(direction.iloc[i-1])
        if old==1:
            direction.iloc[i]=-1 if c.iloc[i]<final_l.iloc[i] else 1
        else:
            direction.iloc[i]=1 if c.iloc[i]>final_u.iloc[i] else -1
        st.iloc[i]=final_l.iloc[i] if direction.iloc[i]==1 else final_u.iloc[i]
    x["supertrend"]=st
    x["st_dir"]=direction
    return x

def aggregate(d, minutes, prefix):
    # M1 timestamps are candle OPEN times. A higher-timeframe candle ending at
    # t is therefore complete and usable by the M1 candle opening at t.
    z=(d.set_index("time")[["open","high","low","close"]]
       .resample(f"{minutes}min",label="right",closed="left",origin="start_day")
       .agg({"open":"first","high":"max","low":"min","close":"last"}).dropna().reset_index())
    z=indicators(z)
    if minutes==15:
        z[prefix+"_fast"]=ema(z.close,20)
        z[prefix+"_slow"]=ema(z.close,50)
        z[prefix+"_trend"]=((z[prefix+"_fast"]>z[prefix+"_slow"]) &
                              (z[prefix+"_fast"]>z[prefix+"_fast"].shift(1))).astype(int)
        z.loc[(z[prefix+"_fast"]<z[prefix+"_slow"]) &
              (z[prefix+"_fast"]<z[prefix+"_fast"].shift(1)),prefix+"_trend"]=-1
        return z[["time",prefix+"_fast",prefix+"_slow",prefix+"_trend"]]
    return z[["time","close","supertrend","st_dir"]].rename(
        columns={"close":prefix+"_close","supertrend":prefix+"_supertrend","st_dir":prefix+"_trend"})

def build_features(d):
    x=indicators(d)
    x["ema20"]=ema(x.close,20)
    x["ema50"]=ema(x.close,50)
    # Previous 20 completed M1 highs/lows; current candle excluded.
    x["donchian_high"]=x.high.shift(1).rolling(20,min_periods=20).max()
    x["donchian_low"]=x.low.shift(1).rolling(20,min_periods=20).min()
    # Choppiness Index, 14 periods.
    tr=pd.concat([(x.high-x.low),(x.high-x.close.shift()).abs(),
                  (x.low-x.close.shift()).abs()],axis=1).max(axis=1)
    tr_sum=tr.rolling(14,min_periods=14).sum()
    span=x.high.rolling(14,min_periods=14).max()-x.low.rolling(14,min_periods=14).min()
    x["chop"]=100*(tr_sum/span.replace(0,float("nan"))).apply(lambda v: __import__("math").log10(v) if pd.notna(v) and v>0 else float("nan"))/__import__("math").log10(14)
    x=x.merge(aggregate(d,5,"m5"),on="time",how="left")
    x=x.merge(aggregate(d,15,"m15"),on="time",how="left")
    x=x.sort_values("time")
    # Carry forward only the most recently completed M5/M15 bar, never future bars.
    x["m5_close"]=x.m5_close.ffill()
    x["m5_supertrend"]=x.m5_supertrend.ffill()
    x["m5_trend"]=x.m5_trend.ffill()
    for c in ["m15_fast","m15_slow","m15_trend"]:
        x[c]=x[c].ffill()
    x["ready"]=x[["m5_trend","m15_trend","donchian_high","donchian_low","chop"]].notna().all(axis=1)
    x["side"]=""
    long=(x.ready & (x.m15_trend==1) & (x.m5_trend==1) &
          (x.close>x.donchian_high) & (x.close>x.ema20) &
          (x.chop<61.8) & (x.atr>0))
    short=(x.ready & (x.m15_trend==-1) & (x.m5_trend==-1) &
           (x.close<x.donchian_low) & (x.close<x.ema20) &
           (x.chop<61.8) & (x.atr>0))
    x.loc[long,"side"]="CALL"
    x.loc[short,"side"]="PUT"
    return x

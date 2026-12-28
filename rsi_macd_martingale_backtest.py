#!/usr/bin/env python3
"""Compare RSI and MACD independently, with and without same-direction martingale retries.
Research only: one-minute OHLC, signal at close, entry next candle open, expiry at its close.
"""
from __future__ import annotations
import argparse, json
from pathlib import Path
import pandas as pd

REQ={"time","open","high","low","close"}

def load_data(path):
    d=pd.read_csv(path)
    missing=REQ-set(d.columns)
    if missing: raise ValueError(f"CSV missing columns: {sorted(missing)}")
    d=d.copy()
    d["time"]=pd.to_datetime(d.time,utc=True,errors="coerce")
    for c in ("open","high","low","close"): d[c]=pd.to_numeric(d[c],errors="coerce")
    d=d.dropna(subset=["time","open","high","low","close"]).sort_values("time").drop_duplicates("time").reset_index(drop=True)
    if len(d)<250: raise ValueError("Need at least 250 valid one-minute candles.")
    return d

def indicators(d):
    x=d.copy()
    delta=x.close.diff()
    gain=delta.clip(lower=0); loss=-delta.clip(upper=0)
    ag=gain.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    al=loss.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    rs=ag/al.replace(0,float("nan"))
    x["rsi14"]=100-100/(1+rs)
    x.loc[(al==0)&(ag>0),"rsi14"]=100
    x.loc[(ag==0)&(al>0),"rsi14"]=0
    x["ema20"]=x.close.ewm(span=20,adjust=False).mean()
    x["ema200"]=x.close.ewm(span=200,adjust=False).mean()
    prev=x.rsi14.shift(1)
    rsi_call=(x.close>x.ema200)&(x.close>x.ema20)&(prev<=50)&(x.rsi14>50)
    rsi_put=(x.close<x.ema200)&(x.close<x.ema20)&(prev>=50)&(x.rsi14<50)
    x["rsi_signal"]=""
    x.loc[rsi_call,"rsi_signal"]="CALL"; x.loc[rsi_put,"rsi_signal"]="PUT"

    fast=x.close.ewm(span=12,adjust=False,min_periods=26).mean()
    slow=x.close.ewm(span=26,adjust=False,min_periods=26).mean()
    x["macd"]=fast-slow
    x["macd_signal_line"]=x.macd.ewm(span=9,adjust=False,min_periods=9).mean()
    p_line=x.macd.shift(1); p_sig=x.macd_signal_line.shift(1)
    cross_up=(p_line<=p_sig)&(x.macd>x.macd_signal_line)
    cross_dn=(p_line>=p_sig)&(x.macd<x.macd_signal_line)
    x["macd_signal"]=""
    x.loc[cross_up&(x.close>x.ema200),"macd_signal"]="CALL"
    x.loc[cross_dn&(x.close<x.ema200),"macd_signal"]="PUT"
    return x

def simulate(x, signal_col, start, end, martingale=False, base=1.0, multiplier=2.0, max_steps=3, payout=.80):
    rows=[]; i=max(0,start); pending=None; level=0
    while i < min(end,len(x)-1):
        if pending is not None:
            side=pending
            repeated=True
        else:
            side=x.at[i,signal_col]
            repeated=False
            if side not in ("CALL","PUT"):
                i+=1; continue
        nxt=i+1
        if (x.at[nxt,"time"]-x.at[i,"time"]).total_seconds()!=60:
            pending=None; level=0; i+=1; continue
        entry=float(x.at[nxt,"open"]); close=float(x.at[nxt,"close"])
        outcome="WIN" if (close>entry if side=="CALL" else close<entry) else "LOSS"
        stake=base*(multiplier**level) if martingale else base
        rows.append({"signal_time_utc":x.at[i,"time"].isoformat(),"entry_time_utc":x.at[nxt,"time"].isoformat(),
          "side":side,"outcome":outcome,"stake_units":stake,"martingale_level":level if martingale else 0,
          "is_recovery_repeat":repeated,"entry_open":entry,"expiry_close":close,
          "net_units":round(stake*payout if outcome=="WIN" else -stake,8)})
        if not martingale or outcome=="WIN":
            pending=None; level=0
        elif level<max_steps:
            pending=side; level+=1
        else:
            # Stop the recovery chain after the configured final loss.
            pending=None; level=0
        i=nxt
    return pd.DataFrame(rows)

def stats(t):
    n=len(t); w=int((t.outcome=="WIN").sum()) if n else 0
    streak=mx=0
    for v in t.outcome if n else []:
        streak=streak+1 if v=="LOSS" else 0; mx=max(mx,streak)
    return {"trades":n,"wins":w,"losses":n-w,"win_rate_pct":round(100*w/n,2) if n else None,
      "max_consecutive_losses":mx,"recovery_repeats":int(t.is_recovery_repeat.sum()) if n else 0,
      "total_stake_units":round(float(t.stake_units.sum()),4) if n else 0,
      "net_units_at_assumed_payout":round(float(t.net_units.sum()),4) if n else 0,
      "max_stake_units":round(float(t.stake_units.max()),4) if n else 0}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("csv")
    p.add_argument("--out-dir",default="reports/rsi_macd_martingale")
    p.add_argument("--base",type=float,default=1.0)
    p.add_argument("--multiplier",type=float,default=2.0)
    p.add_argument("--max-steps",type=int,default=3,help="Three repeats: 1x, 2x, 4x, 8x")
    p.add_argument("--payout",type=float,default=.80,help="Net payout fraction on a win; default 0.80 is an assumption")
    a=p.parse_args()
    if a.base<=0 or a.multiplier<=1 or a.max_steps<0 or not 0<a.payout<=1: p.error("Invalid stake, multiplier, steps, or payout.")
    x=indicators(load_data(a.csv))
    cut=int(len(x)*.70)
    specs={"RSI_EMA200_EMA20":"rsi_signal","MACD_12_26_9_EMA200":"macd_signal"}
    out=Path(a.out_dir); out.mkdir(parents=True,exist_ok=True)
    report={"timeframe":"1-minute candles","entry":"Signal confirmed at candle close; enter next candle open; expire at that candle close.",
      "martingale":{"rule":"After a loss, repeat the exact same CALL/PUT direction on the immediately following candle, even without a new indicator signal. Continue after each loss up to max_steps repeats; a win resets to base; after final allowed loss, stop the chain and wait for a fresh strategy signal.",
        "base_units":a.base,"multiplier":a.multiplier,"max_recovery_repeats":a.max_steps,
        "stake_sequence_units":[round(a.base*a.multiplier**k,4) for k in range(a.max_steps+1)],
        "assumed_net_payout":a.payout,"warning":"Payout is an assumption, not verified broker data. Martingale changes stake-weighted P/L, not signal accuracy."},
      "strategies":{"RSI_EMA200_EMA20":"Existing repository rule: close above/below EMA200 and EMA20 with RSI14 crossing 50 in matching direction.",
        "MACD_12_26_9_EMA200":"New explicit baseline: MACD(12,26) crosses its 9-period signal line; CALL only above EMA200, PUT only below EMA200."},
      "results":{},"data":{"candles":len(x),"start_utc":x.iloc[0].time.isoformat(),"end_utc":x.iloc[-1].time.isoformat(),
        "split":"Chronological 70% train / 30% holdout; each segment is simulated independently and martingale state resets at its boundary."},
      "limitations":["MACD rule is a transparent standard baseline because no standalone MACD script was present in the repository.",
        "No broker payout verification, spread, slippage, latency, execution rejection, or feed mismatch is modeled.",
        "A flat candle is counted as a loss.","Historical tests do not predict future results; no live orders or Telegram signals are sent."]}
    for name,col in specs.items():
        report["results"][name]={}
        frames={}
        for mode in ("base","martingale"):
            full=simulate(x,col,0,len(x),mode=="martingale",a.base,a.multiplier,a.max_steps,a.payout)
            train=simulate(x,col,0,cut,mode=="martingale",a.base,a.multiplier,a.max_steps,a.payout)
            test=simulate(x,col,cut,len(x),mode=="martingale",a.base,a.multiplier,a.max_steps,a.payout)
            frames[mode]=full
            report["results"][name][mode]={"train":stats(train),"holdout":stats(test),"all":stats(full)}
            full.to_csv(out/f"{name}_{mode}_trades.csv",index=False)
    (out/"comparison.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))
if __name__=="__main__": main()

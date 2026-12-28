#!/usr/bin/env python3
"""REYES Wyckoff M30 research engine. Native provider-supplied M30 candles only."""
from __future__ import annotations
import argparse, json
from pathlib import Path
import pandas as pd

REQ={"time","open","high","low","close"}

def load_native_m30(path: str) -> pd.DataFrame:
    d=pd.read_csv(path)
    missing=REQ-set(d.columns)
    if missing: raise ValueError(f"Missing columns: {sorted(missing)}")
    d=d.copy()
    d["time"]=pd.to_datetime(d["time"],utc=True,errors="coerce")
    for c in ("open","high","low","close"): d[c]=pd.to_numeric(d[c],errors="coerce")
    if "volume" in d.columns: d["volume"]=pd.to_numeric(d["volume"],errors="coerce")
    d=d.dropna(subset=["time","open","high","low","close"]).sort_values("time").drop_duplicates("time").reset_index(drop=True)
    if d.empty: raise ValueError("No valid candles")
    if not ((d.time.dt.minute.isin([0,30])) & (d.time.dt.second==0)).all():
        raise ValueError("Timestamps must be aligned to native 30-minute boundaries (HH:00 or HH:30 UTC)")
    gaps=d.time.diff().dropna().dt.total_seconds()
    if not gaps.empty and (gaps % 1800 != 0).any(): raise ValueError("Input timestamps are not aligned to 30-minute candle intervals")
    d["bar_seconds"]=d.time.diff().dt.total_seconds()
    return d

def analyze(d: pd.DataFrame, lookback=20) -> pd.DataFrame:
    x=d.copy()
    x["range"]=x.high-x.low
    x["prior_support"]=x.low.shift(1).rolling(lookback,min_periods=lookback).min()
    x["prior_resistance"]=x.high.shift(1).rolling(lookback,min_periods=lookback).max()
    x["median_spread"]=x["range"].shift(1).rolling(lookback,min_periods=lookback).median()
    x["close_location"]=(x.close-x.low)/(x.high-x.low).replace(0,float("nan"))
    x["volume_ratio"]=float("nan")
    has_volume="volume" in x.columns and x.volume.notna().sum() >= lookback+1
    if has_volume:
        x["volume_avg"]=x.volume.shift(1).rolling(lookback,min_periods=lookback).mean()
        x["volume_ratio"]=x.volume/x.volume_avg.replace(0,float("nan"))
    else:
        x["volume_avg"]=float("nan")
    spring=(x.low < x.prior_support) & (x.close > x.prior_support) & (x.close_location >= .60)
    upthrust=(x.high > x.prior_resistance) & (x.close < x.prior_resistance) & (x.close_location <= .40)
    sos=(x.close > x.prior_resistance) & (x.range >= 1.2*x.median_spread) & (x.close_location >= .75)
    sow=(x.close < x.prior_support) & (x.range >= 1.2*x.median_spread) & (x.close_location <= .25)
    if has_volume:
        spring &= x.volume_ratio <= 1.25
        upthrust &= x.volume_ratio <= 1.25
        sos &= x.volume_ratio >= 1.10
        sow &= x.volume_ratio >= 1.10
    x["event"]=""; x.loc[spring,"event"]="SPRING"; x.loc[upthrust,"event"]="UPTHRUST"
    x.loc[sos,"event"]="SOS"; x.loc[sow,"event"]="SOW"
    x["wyckoff_signal"]=""; x.loc[spring|sos,"wyckoff_signal"]="CALL"; x.loc[upthrust|sow,"wyckoff_signal"]="PUT"

    # Causal trend/structure proxy: EMA alignment plus a positive/negative EMA20 slope.
    x["ema20"]=x.close.ewm(span=20,adjust=False,min_periods=20).mean()
    x["ema50"]=x.close.ewm(span=50,adjust=False,min_periods=50).mean()
    x["bull_structure"]=(x.close>x.ema20)&(x.ema20>x.ema50)&(x.ema20>x.ema20.shift(3))
    x["bear_structure"]=(x.close<x.ema20)&(x.ema20<x.ema50)&(x.ema20<x.ema20.shift(3))

    # Wilder-style RSI(14), calculated only from current and past closes.
    delta=x.close.diff()
    gain=delta.clip(lower=0).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    loss=(-delta.clip(upper=0)).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    rs=gain/loss.replace(0,float("nan"))
    x["rsi14"]=100-(100/(1+rs))
    x.loc[(loss==0)&(gain>0),"rsi14"]=100
    x["signal_base"]=x["wyckoff_signal"]
    x["signal_structure"]=""
    x.loc[(x.wyckoff_signal=="CALL")&x.bull_structure,"signal_structure"]="CALL"
    x.loc[(x.wyckoff_signal=="PUT")&x.bear_structure,"signal_structure"]="PUT"
    x["signal_structure_rsi"]=""
    x.loc[(x.signal_structure=="CALL")&(x.rsi14>=50),"signal_structure_rsi"]="CALL"
    x.loc[(x.signal_structure=="PUT")&(x.rsi14<=50),"signal_structure_rsi"]="PUT"
    x["volume_status"]="confirmed_with_provider_volume" if has_volume else "unavailable_not_used"
    return x

def build_trades(x, signal_col):
    rows=[]
    for i in range(len(x)-1):
        side=x.at[i,signal_col]
        if side not in ("CALL","PUT"): continue
        nxt=x.iloc[i+1]
        if (nxt.time-x.at[i,"time"]).total_seconds()!=1800: continue
        entry=float(nxt.open); exitp=float(nxt.close)
        win=exitp>entry if side=="CALL" else exitp<entry
        rows.append({"signal_time_utc":x.at[i,"time"].isoformat(),"event":x.at[i,"event"],"side":side,
          "entry_time_utc":nxt.time.isoformat(),"entry_open":entry,"expiry_close":exitp,
          "outcome":"WIN" if win else "LOSS","volume_status":x.at[i,"volume_status"]})
    return pd.DataFrame(rows,columns=["signal_time_utc","event","side","entry_time_utc","entry_open","expiry_close","outcome","volume_status"])

def apply_martingale(t, base_units=1.0, multiplier=2.0, max_steps=3):
    """Annotate sequential strategy trades with a capped 2x progression.
    The next available strategy signal uses the next level after a loss.
    A win resets to base; after max_steps escalations, the next trade resets
    to base to cap exposure. This models stake sizing only, not broker payout.
    """
    out=t.copy()
    levels=[]; stakes=[]; level=0
    for outcome in out.get("outcome", []):
        levels.append(level)
        stakes.append(base_units*(multiplier**level))
        if outcome=="WIN":
            level=0
        elif level < max_steps:
            level += 1
        else:
            level=0
    out["martingale_level"]=levels
    out["stake_units"]=stakes
    return out

def stats(t):
    n=len(t); w=int((t.outcome=="WIN").sum()) if n else 0; streak=mx=0
    for z in (t.outcome if n else []):
        streak=streak+1 if z=="LOSS" else 0; mx=max(mx,streak)
    return {"trades":n,"wins":w,"losses":n-w,"win_rate_pct":round(100*w/n,2) if n else None,
      "max_consecutive_losses":mx,
      "martingale_total_stake_units":round(float(t.stake_units.sum()),4) if n and "stake_units" in t else 0,
      "martingale_max_stake_units":round(float(t.stake_units.max()),4) if n and "stake_units" in t else 0,
      "martingale_max_level":int(t.martingale_level.max()) if n and "martingale_level" in t else 0}

def split_stats(trades, split):
    if len(trades):
        times=pd.to_datetime(trades.signal_time_utc,utc=True)
        train=trades[times<split]; holdout=trades[times>=split]
    else: train=holdout=trades
    return {"train":stats(train),"holdout":stats(holdout),"all":stats(trades)}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("csv",help="CSV with native 30-minute OHLC candles; no M1 conversion")
    p.add_argument("--out-dir",default="reports")
    p.add_argument("--martingale-base",type=float,default=1.0,help="Base stake in abstract units")
    p.add_argument("--martingale-multiplier",type=float,default=2.0,help="Stake multiplier after each loss")
    p.add_argument("--martingale-max-steps",type=int,default=3,help="Maximum escalation levels; 3 means 1x, 2x, 4x, 8x")
    a=p.parse_args()
    if a.martingale_base<=0 or a.martingale_multiplier<=1 or a.martingale_max_steps<0:
        p.error("Martingale base must be > 0, multiplier > 1, and max steps >= 0")
    candles=analyze(load_native_m30(a.csv))
    split=candles.iloc[int(len(candles)*.70)].time if len(candles)>1 else candles.iloc[0].time
    variants={
      "wyckoff_only":"signal_base",
      "wyckoff_plus_trend_structure":"signal_structure",
      "wyckoff_plus_trend_structure_plus_rsi":"signal_structure_rsi"
    }
    out=Path(a.out_dir); out.mkdir(parents=True,exist_ok=True)
    results={}; trade_frames={}
    for name,col in variants.items():
        t=apply_martingale(build_trades(candles,col),a.martingale_base,a.martingale_multiplier,a.martingale_max_steps)
        trade_frames[name]=t
        results[name]=split_stats(t,split)
        t.to_csv(Path(a.out_dir)/f"{name}_trades.csv",index=False)
    report={"strategy_comparison":results,"timeframe":"native provider-supplied M30",
      "input_rule":"No resampling or conversion from M1; only native 30-minute OHLC candles accepted",
      "signal_rule":"Evaluate only after completed M30 close; enter next M30 open; expire at its close",
      "split":"chronological 70% train / 30% holdout by candle time, identical for all variants",
      "variants":{
        "wyckoff_only":"Original mechanical Spring/Upthrust/SOS/SOW rules.",
        "wyckoff_plus_trend_structure":"Wyckoff event plus causal trend/structure proxy: close above EMA20, EMA20 above EMA50 and EMA20 rising over 3 bars for CALL; inverse for PUT.",
        "wyckoff_plus_trend_structure_plus_rsi":"Previous variant plus RSI(14) >= 50 for CALL or <= 50 for PUT."
      },
      "rsi_note":"RSI is a confirmation filter, not an independent entry trigger. RSI and EMA values use only current/past candles.",
      "volume":"Relative-volume filter is applied only if provider supplies a usable volume column; otherwise volume is explicitly unavailable.",
      "martingale":{"enabled":True,"base_units":a.martingale_base,"multiplier":a.martingale_multiplier,
        "max_escalation_steps":a.martingale_max_steps,"sequence_units":[round(a.martingale_base*(a.martingale_multiplier**i),4) for i in range(a.martingale_max_steps+1)],
        "rule":"Each next available strategy signal increases stake after a loss; a win resets to base. After the configured maximum escalation level is lost, the following signal resets to base.",
        "limitation":"Stake progression only: broker payout is unknown/not modeled, so recovery or profitability is not claimed. Win rate and signal logic are unchanged."},
      "candles":len(candles),"start_utc":candles.iloc[0].time.isoformat(),"end_utc":candles.iloc[-1].time.isoformat(),
      "limitations":["Wyckoff events and trend structure are mechanical approximations, not full discretionary chart reading.",
        "Forex volume may be tick volume and provider-dependent.","OHLC next-bar simulation omits payout, spread, slippage, latency, execution rejection and feed differences.",
        "Variants must be judged on holdout, not on training results; more filters can reduce trade count without improving expectancy.",
        "No live alerts or broker orders are sent by this script."]}
    candles.to_csv(out/"wyckoff_m30_candles_annotated.csv",index=False)
    (out/"wyckoff_m30_comparison.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))
if __name__=="__main__": main()

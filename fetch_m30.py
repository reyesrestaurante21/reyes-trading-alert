#!/usr/bin/env python3
"""Fetch provider-native EUR/USD 30-minute candles from Twelve Data."""
import argparse, os
from datetime import datetime, timezone, timedelta
from pathlib import Path
import requests
import pandas as pd

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",default="data/EURUSD_M30.csv")
    p.add_argument("--outputsize",type=int,default=5000)
    a=p.parse_args()
    key=os.environ.get("TWELVE_DATA_API_KEY")
    if not key: raise SystemExit("Missing TWELVE_DATA_API_KEY environment variable")
    response=requests.get("https://api.twelvedata.com/time_series",params={
      "symbol":"EUR/USD","interval":"30min","outputsize":min(max(a.outputsize,100),5000),
      "timezone":"UTC","order":"ASC","format":"JSON","apikey":key},timeout=30)
    response.raise_for_status()
    payload=response.json()
    if "values" not in payload:
        raise SystemExit("Twelve Data error: "+str(payload.get("message",payload)))
    d=pd.DataFrame(payload["values"])
    d=d.rename(columns={"datetime":"time"})
    for c in ("open","high","low","close","volume"):
        if c in d.columns: d[c]=pd.to_numeric(d[c],errors="coerce")
    d["time"]=pd.to_datetime(d.time,utc=True,errors="coerce")
    # Only persist bars whose full 30-minute interval has ended.
    now=pd.Timestamp.now(tz="UTC")
    d=d.dropna(subset=["time","open","high","low","close"])
    d=d[d.time+pd.Timedelta(minutes=30)<=now].sort_values("time")
    if len(d)<250: raise SystemExit(f"Only {len(d)} completed native M30 candles returned; need at least 250")
    cols=["time","open","high","low","close"]+(["volume"] if "volume" in d.columns else [])
    Path(a.output).parent.mkdir(parents=True,exist_ok=True)
    d[cols].to_csv(a.output,index=False)
    print(f"Saved {len(d)} completed provider-native M30 candles to {a.output}")
if __name__=="__main__": main()

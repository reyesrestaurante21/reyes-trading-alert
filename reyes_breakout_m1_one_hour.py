#!/usr/bin/env python3
"""REYES BREAKOUT M1 — one-hour observation scanner; alerts only, no orders."""
import os, time, csv
from pathlib import Path
import pandas as pd
import requests

SYMBOL="EUR/USD"
API_URL="https://api.twelvedata.com/time_series"
RUN_SECONDS=3600
POLL_SECONDS=15
TZ="America/Guayaquil"

def fetch():
    key=os.environ.get("TWELVE_DATA_API_KEY")
    if not key: raise RuntimeError("Missing TWELVE_DATA_API_KEY")
    r=requests.get(API_URL,params={"symbol":SYMBOL,"interval":"1min","outputsize":300,
        "timezone":"UTC","order":"ASC","format":"JSON","apikey":key},timeout=25)
    r.raise_for_status(); p=r.json()
    if "values" not in p: raise RuntimeError(f"Twelve Data: {p.get('message',p)}")
    d=pd.DataFrame(p["values"]).rename(columns={"datetime":"time"})
    for c in ("open","high","low","close"): d[c]=pd.to_numeric(d[c],errors="coerce")
    d["time"]=pd.to_datetime(d.time,utc=True,errors="coerce")
    return d.dropna(subset=["time","open","high","low","close"]).sort_values("time").drop_duplicates("time").reset_index(drop=True)

def detect(d):
    now=pd.Timestamp.now(tz="UTC")
    d=d[d.time+pd.Timedelta(minutes=1)<=now].copy().reset_index(drop=True)
    if len(d)<30: raise RuntimeError(f"Insufficient completed candles: {len(d)}")
    i=len(d)-1; a=d.iloc[i]; t=a.time
    if (now-(t+pd.Timedelta(minutes=1))).total_seconds()>150:
        raise RuntimeError("Feed stale: last completed candle older than 150 seconds")
    if d.time.iloc[i]-d.time.iloc[i-1] != pd.Timedelta(minutes=1): return None
    prev=d.iloc[i-3:i]
    if len(prev)!=3 or (prev.time.diff().dropna()!=pd.Timedelta(minutes=1)).any(): return None
    pc=d.close.shift(1)
    tr=pd.concat([d.high-d.low,(d.high-pc).abs(),(d.low-pc).abs()],axis=1).max(axis=1)
    atr=tr.rolling(14,min_periods=14).mean().iloc[i]
    if pd.isna(atr) or atr<=0: return None
    rng=float(prev.high.max()-prev.low.min())
    body=abs(float(a.close-a.open))
    if rng>1.5*atr or body<0.55*atr: return None
    side=None
    if a.close>a.open and a.close>prev.high.max(): side="CALL"
    elif a.close<a.open and a.close<prev.low.min(): side="PUT"
    if not side: return None
    return {"signal_time_utc":t.isoformat(),"signal_time_ecuador":t.tz_convert(TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "side":side,"atr":float(atr),"range":rng,"body":body,"signal_close":float(a.close),
        "prior_high":float(prev.high.max()),"prior_low":float(prev.low.min())}

def telegram(msg):
    token=os.environ.get("TELEGRAM_TOKEN"); chat=os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat: raise RuntimeError("Missing TELEGRAM_TOKEN or TELEGRAM_CHAT_ID")
    r=requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
        data={"chat_id":chat,"text":msg},timeout=20)
    r.raise_for_status()
    if not r.json().get("ok"): raise RuntimeError("Telegram did not confirm message")

def main():
    out=Path("breakout-results"); out.mkdir(exist_ok=True)
    csv_path=out/"reyes_breakout_m1_one_hour.csv"
    fields=["signal_time_ecuador","side","atr","range","body","signal_close","prior_high","prior_low","entry_time_ecuador","entry_open","expiry_close","outcome","status"]
    seen=set(); pending=[]; deadline=time.monotonic()+RUN_SECONDS
    with csv_path.open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
        print("REYES BREAKOUT M1 observation started; paper signals only.")
        while time.monotonic()<deadline:
            try:
                d=fetch(); now=pd.Timestamp.now(tz="UTC")
                closed=d[d.time+pd.Timedelta(minutes=1)<=now].copy().reset_index(drop=True)
                # Resolve prior signals only after their following candle has closed.
                for item in list(pending):
                    target=pd.Timestamp(item["signal_time_utc"])+pd.Timedelta(minutes=1)
                    hit=closed[closed.time==target]
                    if not hit.empty:
                        nxt=hit.iloc[0]; en=float(nxt.open); ex=float(nxt.close)
                        outcome="WIN" if (item["side"]=="CALL" and ex>en) or (item["side"]=="PUT" and ex<en) else "LOSS" if ex!=en else "TIE"
                        row={k:item.get(k,"") for k in fields}
                        row.update({"entry_time_ecuador":target.tz_convert(TZ).strftime("%Y-%m-%d %H:%M:%S"),
                            "entry_open":en,"expiry_close":ex,"outcome":outcome,"status":"evaluated"})
                        w.writerow(row); f.flush(); pending.remove(item)
                        print(f"RESULT {item['side']} {outcome} entry={en} exit={ex}")
                sig=detect(d)
                if sig and sig["signal_time_utc"] not in seen:
                    seen.add(sig["signal_time_utc"]); pending.append(sig)
                    msg=(f"📊 REYES BREAKOUT M1 — PAPER ALERT\nEUR/USD | {sig['side']}\n"
                         f"Vela de ruptura cerrada: {sig['signal_time_ecuador']} Ecuador\n"
                         f"Rango previo 3 velas: {sig['range']:.5f} (máx. 1.5 ATR)\n"
                         f"Cuerpo: {sig['body']:.5f} (mín. 0.55 ATR)\n"
                         f"Cierre ruptura: {sig['signal_close']:.5f}\n"
                         "Regla evaluada: consolidación 3 velas + cierre fuera del rango.\n"
                         "Entrada teórica: siguiente M1 open; evaluación: cierre de esa M1.\n"
                         "PRUEBA EN PAPEL: no ejecutar órdenes; sin garantía.")
                    telegram(msg); print("ALERT sent",sig)
                else: print("No new breakout signal.")
            except Exception as e: print("SCAN ERROR:",repr(e))
            time.sleep(min(POLL_SECONDS,max(0,deadline-time.monotonic())))
        for item in pending:
            w.writerow({**{k:item.get(k,"") for k in fields},"status":"not_evaluated_session_ended","outcome":""})
        print("Observation finished. CSV:",csv_path)
if __name__=="__main__": main()

#!/usr/bin/env python3
import os,time
import pandas as pd,requests
from reyes_momentum_m1 import features
def main():
 end=time.monotonic()+3600; last=None
 while time.monotonic()<end:
  try:
   key=os.environ["TWELVE_DATA_API_KEY"]; r=requests.get("https://api.twelvedata.com/time_series",params={"symbol":"EUR/USD","interval":"1min","outputsize":1000,"timezone":"UTC","order":"ASC","apikey":key},timeout=25); r.raise_for_status(); p=r.json()
   if "values" not in p: raise RuntimeError(p.get("message","No values"))
   d=pd.DataFrame(p["values"]).rename(columns={"datetime":"time"}); d["time"]=pd.to_datetime(d.time,utc=True)
   for c in ["open","high","low","close"]: d[c]=pd.to_numeric(d[c],errors="coerce")
   d=d.dropna().sort_values("time").reset_index(drop=True); now=pd.Timestamp.now(tz="UTC"); d=d[d.time+pd.Timedelta(minutes=1)<=now].reset_index(drop=True)
   if len(d)<150 or (now-(d.time.iloc[-1]+pd.Timedelta(minutes=1))).total_seconds()>180: raise RuntimeError("Insufficient or stale M1 data")
   x=features(d); q=x.iloc[-1]; stamp=q.time.isoformat()
   if stamp!=last:
    last=stamp
    if q.side in ("CALL","PUT"):
     token=os.environ["TELEGRAM_TOKEN"]; chat=os.environ["TELEGRAM_CHAT_ID"]; local=q.time.tz_convert("America/Guayaquil").strftime("%Y-%m-%d %H:%M:%S")
     side="HIGHER / CALL" if q.side=="CALL" else "LOWER / PUT"; grade="FUERTE" if q.score>=80 else "MEDIA"
     msg=(f"📡 REYES MOMENTUM M1\nEUR/USD FOREX — {side}\nFuerza técnica: {q.score:.0f}/100 ({grade})\nM15 EMA: {q.m15_ema9:.5f}/{q.m15_ema21:.5f}\nM5 EMA: {q.m5_ema9:.5f}/{q.m5_ema21:.5f}\nRSI {q.rsi:.1f} | ADX {q.adx:.1f} | +DI {q.pdi:.1f} | -DI {q.mdi:.1f}\nROC {q.roc:.2f} | ATR {q.atr:.5f}\nVela cerrada: {local} Ecuador\nEvaluación: siguiente vela M1. Puntuación técnica, no probabilidad. No ejecuta operaciones.")
     z=requests.post(f"https://api.telegram.org/bot{token}/sendMessage",data={"chat_id":chat,"text":msg},timeout=20); z.raise_for_status()
     if not z.json().get("ok"): raise RuntimeError("Telegram did not confirm")
     print("Telegram alert",side,q.score,local)
    else: print(stamp,"no signal")
  except Exception as e: print("SCAN ERROR",repr(e))
  time.sleep(10)
if __name__=="__main__": main()

# REYES TRADING — MOMENTUM M1
EUR/USD Forex multi-timeframe analyzer. REYES Sports is separate.

- Closed M1 candles, plus closed M5/M15 trend context.
- Directional score: M15 EMA9/21 (15), M5 EMA9/21 (20), M1 EMA9/21 (15), RSI (10), DMI (10), ADX>=18 (10), ROC (10), candle direction (5), ATR present (5).
- CALL/PUT when score >=65 and exceeds opposite score by >=10. 80-100 FUERTE; 65-79 MEDIA. Score is not a win probability.
- Live scanner uses Twelve Data EUR/USD non-OTC and sends Telegram alerts; no broker execution.
- Workflows: REYES MOMENTUM M1 - one hour; REYES MOMENTUM M1 - six month backtest.
- Required scanner secrets: TWELVE_DATA_API_KEY, TELEGRAM_TOKEN, TELEGRAM_CHAT_ID.
- Backtest uses Dukascopy BID M1; excludes spread, slippage, latency, commissions and execution effects.

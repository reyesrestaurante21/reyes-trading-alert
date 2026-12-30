# REYES TRADING ALERT — M1 ONLY

This repository runs one strategy only: **EUR/USD M1 ADX/DMI/RSI with engulfing-candle confirmation**. REYES SPORTS is a separate project and is not modified.

## Active M1 rules
- Indicators: ADX(14), DMI(14), RSI(14), calculated from completed one-minute candles.
- CALL: ADX > 25; +DI crosses above -DI; RSI > 50; bullish real-body engulfing candle.
- PUT: ADX > 25; -DI crosses above +DI; RSI < 45; bearish real-body engulfing candle.
- Signal is evaluated after candle close; reference entry is the next M1 candle open and expiry is one minute later.
- Only EUR/USD non-OTC data from Twelve Data is requested.
- The scanner checks for fresh, completed candles and suppresses repeat alerts for the same candle during its one-hour session.

## Run
Run the GitHub Actions workflow **REYES ADX DMI RSI M1 - one hour** manually. It scans for one hour and sends qualifying alerts to Telegram.

Required GitHub Actions secrets:
- `TWELVE_DATA_API_KEY`
- `TELEGRAM_TOKEN`
- `TELEGRAM_CHAT_ID`

Python dependencies are in `requirements.txt`.

## Important limitations
- This is an alert scanner only. It does not connect to a broker or place trades.
- Historical backtests do not guarantee future performance and do not model payout, spread, slippage, latency, or execution rejection.
- The M1 test previously run on the historical CSV produced 34 wins, 20 losses and 3 ties (62.96% among 54 decided outcomes). This is a limited historical sample, not a live-performance estimate.
- Candle timestamps from historical CSVs must not be assumed to be Ecuador time unless the source documents the timezone.

# REYES TRADING ALERT

Independent project; it does not modify REYES SPORTS.

## Current status
- Telegram delivery test: configured through GitHub Actions secrets.
- Backtest engine: EMA200 + EMA20 + RSI14 cross of 50.
- Live market feed and real-time signal dispatch: NOT enabled yet.
- No broker connection and no automatic order placement.

## Strategy rules
- CALL: candle closes above EMA200 and EMA20, and RSI(14) crosses upward through 50.
- PUT: candle closes below EMA200 and EMA20, and RSI(14) crosses downward through 50.
- Signal is confirmed at candle close.
- Entry is the next one-minute candle open; expiry is that candle close.
- Missing/non-consecutive one-minute candles are excluded.

## Run a historical backtest
Put the CSV in the repository at `data/EURUSD_1M.csv`. Required headers:
`time,open,high,low,close`.

On a computer or GitHub Actions runner:
```bash
pip install -r requirements.txt
python backtest.py data/EURUSD_1M.csv --out-dir reports
```
Outputs:
- `reports/backtest.json`: 70% chronological train / 30% holdout metrics.
- `reports/trades.csv`: every qualifying historical trade and outcome.

## GitHub secrets
Already configured:
- `TELEGRAM_TOKEN`
- `TELEGRAM_CHAT_ID`

Never commit or share the Telegram token.

## Important limitation before live alerts
GitHub Actions scheduled workflows are not a reliable one-minute execution clock (scheduled runs can be delayed and are not guaranteed to run every minute). A one-minute binary-options expiry requires a low-latency, continuously running candle feed. Before enabling live alerts, choose and configure a market-data provider/API key and a runtime that can process every closed one-minute candle. Alerts will be research signals only; no guaranteed win rate is claimed.


## M30 strategy (new research baseline)
- Script: `strategy_30m.py`
- Input: one-minute OHLC CSV; only complete, uninterrupted 30-minute candles are aggregated.
- CALL/PUT conditions: EMA200 trend + EMA20 filter + RSI14 cross of 50.
- Signal is evaluated only after an M30 candle closes.
- Historical test entry: next M30 candle open; expiry: its close (30 minutes).
- Run manually in GitHub Actions: **REYES - M30 historical backtest**.
- Baseline report: `reports/baseline_ema200_ema20_rsi14_m30.md`.

The current M30 holdout win rate is 42.11% (19 trades). This is not strong enough for live-money use. Live Telegram M30 alerts remain disabled until a real-time EUR/USD feed and reliable runtime are configured. GitHub scheduled jobs can be delayed; do not treat them as exact candle-close execution.

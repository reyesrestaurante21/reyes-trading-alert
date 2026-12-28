# REYES TRADING ALERT

Independent project; it does not modify REYES SPORTS.

## Current research configuration
- Market: EUR/USD (non-OTC feed only; broker quote differences must be checked).
- Strategy under evaluation: Wyckoff event model.
- Timeframe: native provider-supplied M30 candles.
- Entry simulation: next M30 candle open; expiry at that candle close (30 minutes).
- Live alerts and broker execution: NOT enabled.

## Wyckoff M30 research
Run `python wyckoff_m30.py data/EURUSD_M30.csv --out-dir reports`.

Required CSV columns: `time,open,high,low,close`; optional `volume`.
The input must already contain actual 30-minute candles from the data provider. The script rejects irregular timestamps and NEVER resamples one-minute candles.

Mechanical event approximations:
- Spring: sweeps below the prior 20-candle support and closes back above it.
- Upthrust: sweeps above the prior 20-candle resistance and closes back below it.
- SOS: closes above prior 20-candle resistance with expanded candle spread.
- SOW: closes below prior 20-candle support with expanded candle spread.
- If provider volume is present, relative-volume filters are applied. If absent, the report explicitly says volume is unavailable.

These rules are an initial systematic approximation of Wyckoff, not a substitute for full contextual chart reading. Results must be validated on a sufficiently large, separate historical sample before considering alerts.

## GitHub Actions
Run **REYES - Wyckoff native M30 backtest** manually. Put a native M30 CSV at `data/EURUSD_M30.csv` or supply another repository path.

## Telegram secrets
Already configured:
- `TELEGRAM_TOKEN`
- `TELEGRAM_CHAT_ID`

Never commit or share the Telegram token.

## Safety and limitations
- The existing EMA/RSI scripts are retained for historical comparison only; they are not the active strategy specification.
- No signal should be called guaranteed or described as 80% effective without statistically sound out-of-sample evidence.
- Historical OHLC simulation does not model payout, spread, slippage, latency, execution rejection, or feed differences.
- Forex volume may be tick volume rather than centralized traded volume.
- Live Telegram signal dispatch is not enabled until a real M30 data feed, reliable scheduler/runtime, and duplicate-signal protection are implemented and tested.
- No broker connection or automatic order placement is implemented.

## Wyckoff M30 confirmation comparison
The current backtest compares three variants on the exact same native M30 candles and chronological 70/30 split:
1. `wyckoff_only`: original Spring / Upthrust / SOS / SOW event model.
2. `wyckoff_plus_trend_structure`: Wyckoff event plus a causal trend/structure proxy (close vs EMA20, EMA20 vs EMA50, and EMA20 slope over 3 bars).
3. `wyckoff_plus_trend_structure_plus_rsi`: variant 2 plus RSI(14) confirmation (RSI >= 50 for CALL; <= 50 for PUT).

Run **REYES - Wyckoff native M30 backtest** manually from GitHub Actions. The artifact now includes:
- `wyckoff_m30_comparison.json`: train, holdout and total results for all three variants.
- `wyckoff_only_trades.csv`
- `wyckoff_plus_trend_structure_trades.csv`
- `wyckoff_plus_trend_structure_plus_rsi_trades.csv`
- `wyckoff_m30_candles_annotated.csv`

Decision rule: compare primarily the holdout results, not the training results. Check trade count and loss streak as well as win rate. With an 80% payout, the theoretical break-even win rate is 55.56% before costs; historical OHLC wins do not guarantee a profitable live result. No variant is automatically promoted to live alerts.


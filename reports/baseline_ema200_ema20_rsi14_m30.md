# REYES TRADING — M30 baseline

Source: user's EURUSD 1-minute CSV, 2026-11-26 through 2026-12-25 (UTC).
The script aggregated only complete, uninterrupted 30-minute bars.

- Complete M30 candles: 981
- Period: 2026-11-26 00:00 UTC to 2026-12-24 21:30 UTC
- Rule: EMA200 trend + EMA20 filter + RSI14 cross of 50
- Signal: after the M30 candle closes
- Entry: next complete M30 candle open
- Expiry: close of that next M30 candle (30 minutes)
- Split: chronological 70% train / 30% holdout

| Segment | Trades | Wins | Losses | Win rate | Max losing streak |
|---|---:|---:|---:|---:|---:|
| Train | 31 | 16 | 15 | 51.61% | 4 |
| Holdout | 19 | 8 | 11 | 42.11% | 5 |
| All | 50 | 24 | 26 | 48.00% | 5 |

## Interpretation

The holdout result (42.11%) is not strong enough to justify live-money use. M30 produced fewer trades than M1, but the holdout result did not improve. This is not evidence of an 80% or 90% strategy.

This backtest does not model IQ Option payout, spread, slippage, latency, feed differences, or execution rejection. A flat candle is counted as a loss. Historical performance does not predict future performance.

Live Telegram signals are not enabled: a verified real-time EUR/USD candle provider and a reliable always-on scheduler are still required.

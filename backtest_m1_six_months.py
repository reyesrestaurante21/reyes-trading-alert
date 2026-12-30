#!/usr/bin/env python3
"""Six-month REYES M1 backtest. Keeps the live strategy rules unchanged."""
from __future__ import annotations
import argparse
from pathlib import Path
import pandas as pd

PERIOD = 14
ADX_MIN = 25.0
TZ_LOCAL = "America/Guayaquil"


def wilder(series: pd.Series) -> pd.Series:
    return series.ewm(alpha=1 / PERIOD, adjust=False, min_periods=PERIOD).mean()


def load_data(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    required = {"timestamp", "open", "high", "low", "close"}
    if not required.issubset(df.columns):
        raise ValueError(f"CSV columns missing: {sorted(required - set(df.columns))}")
    # dukascopy-node CSV timestamps are Unix epoch milliseconds in UTC.
    df["time"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True, errors="coerce")
    for c in ("open", "high", "low", "close"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = (df.dropna(subset=["time", "open", "high", "low", "close"])
            .sort_values("time").drop_duplicates("time").reset_index(drop=True))
    if df.empty:
        raise ValueError("No valid OHLC rows found.")
    return df


def run_backtest(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    high, low, close = df.high, df.low, df.close
    up_move, down_move = high.diff(), -low.diff()
    plus_dm, minus_dm = pd.Series(0.0, index=df.index), pd.Series(0.0, index=df.index)
    plus_dm[(up_move > down_move) & (up_move > 0)] = up_move
    minus_dm[(down_move > up_move) & (down_move > 0)] = down_move
    prev_close = close.shift(1)
    tr = pd.concat([high-low, (high-prev_close).abs(), (low-prev_close).abs()], axis=1).max(axis=1)
    atr = wilder(tr)
    plus_di = 100 * wilder(plus_dm) / atr.replace(0, float("nan"))
    minus_di = 100 * wilder(minus_dm) / atr.replace(0, float("nan"))
    denom = (plus_di + minus_di).replace(0, float("nan"))
    dx = 100 * (plus_di - minus_di).abs() / denom
    adx = wilder(dx)

    change = close.diff()
    avg_gain = wilder(change.clip(lower=0))
    avg_loss = wilder(-change.clip(upper=0))
    rs = avg_gain / avg_loss.replace(0, float("nan"))
    rsi = 100 - 100 / (1 + rs)
    rsi[(avg_loss == 0) & (avg_gain > 0)] = 100

    rows = []
    for i in range(1, len(df) - 1):
        needed = [adx.iloc[i], plus_di.iloc[i], minus_di.iloc[i],
                  plus_di.iloc[i-1], minus_di.iloc[i-1], rsi.iloc[i]]
        if any(pd.isna(v) for v in needed):
            continue
        po, pc = float(df.open.iloc[i-1]), float(close.iloc[i-1])
        co, cc = float(df.open.iloc[i]), float(close.iloc[i])
        bullish_engulf = pc < po and cc > co and co <= pc and cc >= po
        bearish_engulf = pc > po and cc < co and co >= pc and cc <= po
        adx_ok = float(adx.iloc[i]) > ADX_MIN
        call = (adx_ok and plus_di.iloc[i-1] <= minus_di.iloc[i-1]
                and plus_di.iloc[i] > minus_di.iloc[i] and rsi.iloc[i] > 50
                and bullish_engulf)
        put = (adx_ok and minus_di.iloc[i-1] <= plus_di.iloc[i-1]
               and minus_di.iloc[i] > plus_di.iloc[i] and rsi.iloc[i] < 45
               and bearish_engulf)
        if not (call or put):
            continue
        entry_i = i + 1
        if df.time.iloc[entry_i] - df.time.iloc[i] != pd.Timedelta(minutes=1):
            continue
        side = "CALL" if call else "PUT"
        entry_open = float(df.open.iloc[entry_i])
        exit_close = float(df.close.iloc[entry_i])
        outcome = "WIN" if ((side == "CALL" and exit_close > entry_open)
                            or (side == "PUT" and exit_close < entry_open)) else (
                  "LOSS" if exit_close != entry_open else "TIE")
        t_utc = df.time.iloc[entry_i]
        t_local = t_utc.tz_convert(TZ_LOCAL)
        rows.append({
            "signal_time_utc": df.time.iloc[i].isoformat(),
            "entry_time_utc": t_utc.isoformat(),
            "entry_time_ecuador": t_local.strftime("%Y-%m-%d %H:%M:%S"),
            "month_ecuador": t_local.strftime("%Y-%m"),
            "hour_ecuador": t_local.hour,
            "weekday_ecuador": t_local.day_name(),
            "side": side, "outcome": outcome,
            "adx": float(adx.iloc[i]), "plus_di": float(plus_di.iloc[i]),
            "minus_di": float(minus_di.iloc[i]), "rsi": float(rsi.iloc[i]),
            "entry_open": entry_open, "exit_close_1m": exit_close,
            "price_change": exit_close - entry_open,
        })
    trades = pd.DataFrame(rows)
    wins = int((trades.outcome == "WIN").sum()) if not trades.empty else 0
    losses = int((trades.outcome == "LOSS").sum()) if not trades.empty else 0
    ties = int((trades.outcome == "TIE").sum()) if not trades.empty else 0
    decisive = wins + losses
    stats = {
        "data_start_utc": df.time.min().isoformat(),
        "data_end_utc": df.time.max().isoformat(),
        "rows": len(df),
        "gap_count": int((df.time.diff().dropna() != pd.Timedelta(minutes=1)).sum()),
        "signals": len(trades), "wins": wins, "losses": losses, "ties": ties,
        "win_rate_ex_ties_pct": (100 * wins / decisive) if decisive else 0.0,
    }
    return trades, stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="download/eurusd-m1-bid-2026-06-30-2026-12-30.csv")
    ap.add_argument("--outdir", default="backtest-results")
    args = ap.parse_args()
    data = load_data(Path(args.csv))
    trades, s = run_backtest(data)
    out = Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)
    trades.to_csv(out / "reyes_m1_trades_6m.csv", index=False)
    decisive = s["wins"] + s["losses"]
    lines = [
        "# REYES — Backtest M1 de seis meses",
        "",
        f"- Datos: {s['data_start_utc']} a {s['data_end_utc']} (UTC)",
        f"- Velas válidas: {s['rows']:,}",
        f"- Huecos entre minutos: {s['gap_count']:,}",
        "- Reglas: ADX(14)>25; cruce DMI(14); RSI CALL>50 / PUT<45; envolvente de cuerpo real.",
        "- Entrada: apertura de la siguiente vela M1; salida: cierre de esa misma vela.",
        "- Horario mostrado: America/Guayaquil (UTC-5).",
        "- Fuente: Dukascopy BID M1; resultados pueden diferir del feed del broker/Twelve Data.",
        "",
        "## Resultado general",
        f"- Señales válidas: {s['signals']}",
        f"- Ganadas: {s['wins']} | Perdidas: {s['losses']} | Empates: {s['ties']}",
        f"- Acierto sin empates: {s['win_rate_ex_ties_pct']:.2f}% ({s['wins']}/{decisive})" if decisive else "- Acierto sin empates: no calculable",
        "",
        "## Sensibilidad a payout (1 unidad por operación; empates devuelven stake)",
    ]
    for payout in (0.70, 0.75, 0.80, 0.85, 0.90):
        net = s["wins"] * payout - s["losses"]
        lines.append(f"- Payout {payout:.2f}: resultado simulado {net:+.2f} unidades")
    lines += ["", "## Por mes (hora Ecuador)"]
    if trades.empty:
        lines.append("No se detectaron señales válidas.")
    else:
        monthly = trades.groupby("month_ecuador").outcome.agg(
            signals="count",
            wins=lambda x: int((x == "WIN").sum()),
            losses=lambda x: int((x == "LOSS").sum()),
            ties=lambda x: int((x == "TIE").sum()))
        for month, r in monthly.iterrows():
            n = int(r.wins + r.losses)
            wr = 100 * r.wins / n if n else 0
            lines.append(f"- {month}: {int(r.signals)} señales; {int(r.wins)}W/{int(r.losses)}L/{int(r.ties)}E; acierto {wr:.2f}%")
        lines += ["", "## Por hora de Ecuador"]
        hourly = trades.groupby("hour_ecuador").outcome.agg(
            signals="count",
            wins=lambda x: int((x == "WIN").sum()),
            losses=lambda x: int((x == "LOSS").sum()),
            ties=lambda x: int((x == "TIE").sum()))
        for hour, r in hourly.iterrows():
            n = int(r.wins + r.losses)
            wr = 100 * r.wins / n if n else 0
            lines.append(f"- {int(hour):02d}:00: {int(r.signals)} señales; {int(r.wins)}W/{int(r.losses)}L/{int(r.ties)}E; acierto {wr:.2f}%")
    lines += [
        "",
        "## Limitaciones",
        "- El backtest no modela spread, latencia, deslizamiento ni rechazo de órdenes.",
        "- La simulación payout es sensibilidad hipotética, no beneficio garantizado.",
        "- Los empates se excluyen del porcentaje de acierto y no generan ganancia/pérdida en la simulación.",
        "- Los precios BID no reproducen necesariamente la cotización ni las reglas de expiración de una plataforma OTC/binaria.",
    ]
    (out / "REYES_M1_BACKTEST_6M.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

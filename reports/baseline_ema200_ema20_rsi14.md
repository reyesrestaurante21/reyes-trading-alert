# Baseline histórico — EMA200 + EMA20 + RSI14

**Activo:** EUR/USD, velas de 1 minuto  
**Archivo analizado:** `EURUSD_1M_2026-11-26_2026-12-26.csv`  
**Filas válidas:** 30.428  
**Rango real del archivo:** 2026-11-26 00:00 UTC a 2026-12-25 07:58 UTC  
**División:** 70% entrenamiento / 30% holdout cronológico.

## Reglas probadas
- CALL: cierre por encima de EMA200 y EMA20, con RSI14 cruzando al alza el nivel 50.
- PUT: cierre por debajo de EMA200 y EMA20, con RSI14 cruzando a la baja el nivel 50.
- La señal se confirma al cierre de la vela; entrada en la apertura de la siguiente vela; resultado al cierre de esa vela.
- Se descartaron seis señales donde faltaba continuidad exacta de un minuto.
- Un empate se cuenta como pérdida.

## Resultados

| Segmento | Operaciones | Ganadas | Perdidas | Acierto |
|---|---:|---:|---:|---:|
| Entrenamiento (70%) | 1.106 | 486 | 620 | 43,94% |
| Holdout (30%) | 526 | 223 | 303 | 42,40% |
| Total | 1.632 | 709 | 923 | 43,44% |

**Máxima racha de pérdidas observada:** 10 en entrenamiento; 11 en holdout y total.

## Interpretación
Este primer test **no valida la estrategia para operar dinero real**. El acierto del holdout fue 42,40%. Si una operación binaria pagara 80% neto cuando gana, el punto de equilibrio matemático sería aproximadamente 55,56% de acierto, antes de otros costos. Por tanto, con este conjunto de datos y estas reglas, el resultado no es rentable bajo ese supuesto de pago.

No se debe afirmar que esta estrategia tiene 80% o 90% de efectividad. El backtest tampoco modela payout real de IQ Option, spread, latencia, ejecución, cambios de precio del broker ni diferencias entre fuentes de velas.

**Decisión:** no activar señales para dinero real. Primero investigar y validar otra configuración en datos nuevos, manteniendo separado el holdout y evitando ajustar la estrategia mirando ese mismo holdout.

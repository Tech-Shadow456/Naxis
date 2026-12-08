# NAXIS status
All stages are built in one package. Update this file after any change.

| Stage | What | Where | Tested |
|---|---|---|---|
| 0 | Brain hardware check | app/hwcheck.py | yes |
| 1 | Database (17 tables) | app/db.py | yes |
| 2 | Market data engine (CoinDCX prices + Binance candles, auto fallback, stale-data guard) | app/market.py, app/monitor.py, app/diagnose.py | with fake exchange only |
| 3 | Indicators and scanner | app/indicators.py, app/scanner.py | yes |
| 4 | News engine | app/news.py | with sample feeds only |
| 5 | Prediction + evaluation | app/predictor.py, app/evaluator.py | yes (synthetic data) |
| 6 | Paper positions + stop-loss guard | app/paper.py | yes |
| 7 | Learning, approval, rollback | app/learning.py | yes |
| 8 | Dashboard (9 pages) | static/, app/server.py | all pages load, no JS errors |
| 9 | Assistant + Brain | app/assistant.py, app/brain.py | assistant yes; Brain needs Ollama |
| 11 | Momentum alerts (your bot's rules, cooldown, filters, judged later) | app/momentum.py, Momentum page | yes |
| 10 | Security, backups, launch | app/backup.py, run.sh | yes |

Not yet tested: live CoinDCX responses, live news feeds, the Brain on your PC.

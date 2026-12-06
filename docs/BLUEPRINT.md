# NAXIS BLUEPRINT (locked plan, PC version)

Paste this at the start of any new chat so nothing gets mixed up. Change it only when the user says so.

## 1. What NAXIS is
One app on the user's Linux Mint PC that is both:
1. A **crypto market monitor and predictor** for CoinDCX spot pairs (USDT and INR).
2. A **personal assistant** with chat inside the same dashboard.

Read-only: no exchange keys, no real orders, paper trading only. The user decides every real buy and sell.

## 2. Hardware limits (decisions follow from these)
Intel Pentium E5400 (2 cores, old), 3.8 GB RAM, 1.9 GB swap, 119 GB SSD, Linux Mint 22.3, Python 3.12.
- Pure Python + SQLite + standard libraries. No heavy packages.
- One lightweight background process. Only one big chart open at a time.
- A local language model (the Brain, section 3c) is added after a hardware check proves it runs at a usable speed. Small model only, downloaded only with the user's permission.

## 3. What it monitors (all coins, in tiers so the PC copes)
| Tier | What | How often |
|---|---|---|
| 1 | Every USDT and INR spot pair (price, volume, 24h change, spread) from one ticker call | every 10-15 s |
| 2 | About 30 most liquid coins + watchlist: candles, indicators, order book, prediction | every 30-60 s |
| 3 | Coins the user holds (positions): price | every 5 s |

"Live" means a few seconds behind, by polling. A real-time stream is only added if CoinDCX offers it and the PC handles it.

## 3b. World crypto news (added)
- **Sources:** free public RSS feeds from major crypto news sites (for example CoinDesk, Cointelegraph, Decrypt) plus general world and finance headlines. Headlines, links and short summaries only. No paywalled scraping, no keys needed at first.
- **How often:** every 10 minutes, low memory. Duplicates removed. Every item stored with its time, so it can be tested later without look-ahead.
- **Matching:** each headline is matched to coins by name and symbol (for example "Solana", "SOL"); general news (regulation, exchange hacks, interest rates) is marked "market-wide".
- **Scoring:** a simple word-based sentiment score (positive / negative / neutral) plus **event flags**: hack, ban, delisting, lawsuit, ETF approval, listing. No heavy AI model, so it fits 4 GB.
- **Use 1, event warnings (most useful):** if bad news hits a coin you hold, the stop-loss guard shows a warning with the headline.
- **Use 2, prediction feature:** news score and news volume become extra inputs to the prediction model. They are kept ONLY if experiments show they beat the baseline on later, unseen data. If they do not help, NAXIS says so and ignores them.
- **Honest limit:** news usually moves price within seconds, and bots react faster than a home PC. Expect a small improvement at best for 60-minute predictions. History starts empty, so news needs several weeks of collected data before it can be judged.
- **Dashboard:** a "Breaking news" panel on Home and a news tab on each coin page, like the news panel in the user's screenshot.

## 3c. The Brain (local language model, added at the user's request)
**Jobs:** (1) talking and remembering, (2) coding help and error explanations, (3) explaining predictions in plain words, (4) reading news headlines and giving a second opinion.
**Not its job:** the numeric prediction. That stays with the statistical model (section 5).
**Brain as a predictor:** the Brain may give an UP / DOWN / EXPIRED opinion with a short reason. Every opinion is saved and scored against real outcomes exactly like the statistical model. It only gets a say in alerts if its measured accuracy beats the baseline on later, unseen data.
**Model and tool:** a very small model (0.5B to 1.5B parameters, 4-bit) through Ollama or llama.cpp, whichever runs on this CPU. Needs about 1 GB RAM. Loaded only when the user chats or asks for an explanation, then released, so scanning keeps running.
**Hardware check first (Stage 0):** the Pentium E5400 is old and may lack AVX. The check measures real speed (words per second). If it is too slow, the Brain is limited to short answers or stays off, and NAXIS still works fully without it. A stronger PC later upgrades the Brain with no other changes.
**Privacy:** runs fully on the PC, no cloud, nothing leaves the machine.

## 4. Dashboard (one only, professional dark style like the user's screenshots)
Runs locally at http://127.0.0.1:8000, opened in the browser as an app. One server, one set of pages, built once.
- **Home / Assistant:** greeting, chat box, alerts, summary cards, system health.
- **Market:** table of all coins (price, 24h, 7d trend, volume, score, prediction), sortable, filterable.
- **News:** latest headlines, coin-matched, with sentiment and event flags.
- **Coin detail:** live candle chart, related news, volume, moving averages, RSI, order book buyers vs sellers, prediction with probability and reasons.
- **Positions:** coins the user bought (entered manually): average buy price, live profit/loss after fees, GST and TDS, stop-loss and target lines, staged warnings.
- **Predictions:** every prediction, its outcome (UP / DOWN / EXPIRED), accuracy and calibration.
- **Learning:** experiments vs baseline, proposed upgrades, approve / reject, rollback.
- **Settings:** watchlist, thresholds, backups, data health.

## 5. Predictions
- Question: within 60 minutes, does price rise 4% first (UP), fall 2% first (DOWN) or neither (EXPIRED)?
- Output: probabilities, never certainty, with plain reasons.
- Tested in time order only (train on past, test on later). No look-ahead. No fake data shown as real performance.
- Alerts only if measured accuracy and net profit after costs justify it. If the model is weak, the app says so.
- CoinDCX costs: buy 0.59% (0.5% fee + 18% GST), sell 1.59% (+1% TDS), round trip about 2.2%, plus 30% tax on profits.

## 6. Stop-loss guard (special watching of bought coins)
User enters coin, buy price, quantity, stop, target. NAXIS watches every few seconds and warns in stages: weakening, near stop, stop hit, profit slipping from peak, target reached. Each warning shows net loss or profit after all costs. Alerts: sound + notification on the PC, and an optional Telegram message for when away from the PC (needs the PC on).

## 7. Learning and upgrades
Experiments are compared with a baseline and recorded. NAXIS only proposes changes. The user approves each upgrade explicitly. Every approved version can be rolled back. Backups and restore instructions included.

## 8. Build stages (one at a time, each tested before the next)
0. Brain hardware check (CPU flags, RAM, one small test model, measured speed).
1. Fresh project folder, environment, database (market data, candles, news, predictions, outcomes, positions, experiments, settings, alerts) + tests.
2. Market data engine: CoinDCX public data, timeouts, rate limits, validation, tiered monitoring, stores candles.
3. Indicators and market scanner (all coins, trends, scores).
4. News engine: fetch, store, match to coins, score, event flags.
5. Prediction model + evaluation, calibration, accuracy tracking (news features tested as an experiment).
6. Paper-trading, positions and the stop-loss guard with alerts and news warnings.
7. Learning engine, experiments, approvals, rollback.
8. Dashboard: backend API + all pages with live charts.
9. Assistant chat inside the dashboard, powered by the Brain (data-aware, news-aware, project-aware, local history, coding help, prediction explanations, scored opinions).
10. Security, backups, restore, tests, launch scripts (auto-start only with the user's permission).
11. Android app (only after the PC app is stable).

## 9. Rules to prevent mix-ups
- New clean folder `~/NAXIS`. The old `NAXIS_PC` stays untouched as a reference and is not edited.
- Every file given in full. Exact commands, where to run them, and what success looks like. The user never writes code.
- A file is never referenced before it is created.
- No `_v2`, `_plus` or duplicate files. One version of everything; Git keeps history. One commit per finished stage.
- `STATUS.md` in the project lists finished stages and the current one, updated at every stage.
- The user pastes test output after each stage; the next stage starts only if tests pass.
- Honest reporting: failures and weak accuracy are shown, never hidden.

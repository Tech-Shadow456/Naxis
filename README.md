# NAXIS: setup guide (PC, Linux Mint)

Needs only Python 3 (already on Mint). No pip packages, no virtual environment, no Ollama required.
Everything stays on your PC. Read-only: NAXIS never places orders and never asks for exchange keys.

## 1. Unzip
Download `NAXIS.zip` to Downloads. Open the Terminal (Ctrl + Alt + T) and run:
```
cd ~
unzip ~/Downloads/NAXIS.zip -d ~/
cd ~/NAXIS
ls
```
You should see: README.md, app, static, tests, run.sh and more. If `unzip` is missing: `sudo apt install -y unzip`.
All later commands are run inside `~/NAXIS`. If you open a new terminal, type `cd ~/NAXIS` first.

## 2. Run the tests (about 10 seconds)
```
python3 -m unittest discover -s tests
```
Success ends with `OK` (about 195 tests).

## 3. Stage 0: can this PC run the Brain?
```
python3 -m app.cli hardware
```
It prints your CPU features, RAM and a verdict. Nothing is installed. The Brain is optional.

## 4. Test the live connections, then download real history
NAXIS takes **live prices from CoinDCX** (so your INR prices are exact) and **live candles and order book from Binance**
(free, no key, very reliable; the same coin moves the same way on every exchange). If one fails it falls back automatically.
First run the connection doctor:
```
python3 -m app.cli diagnose
```
You should see several `[PASS]` lines and a RECOMMENDED line. If lines say `[FAIL]`, copy the whole output and send it to Claude.
Then create the database and download history:
```
python3 -m app.cli init
python3 -m app.cli backfill 30
```
Expected: "Loading coin list from CoinDCX", then lines like `1/30 BTCUSDT: 1000 candles`, then `Done`.
If it shows FAILED for many coins or errors immediately, copy the whole output and send it to Claude.
(The connections were written from the exchanges' public documentation and could not be tested live from where I built them,
which is why `diagnose` exists. Nothing else needs to be installed.)
To change a source later: `python3 -m app.cli source` shows them, `python3 -m app.cli source candles coindcx` changes one.

## 5. Train and compare models (takes several minutes on an old PC)
```
python3 -m app.cli train
```
You see, for each model: how many rows it trained on, how many NEWER unseen rows it was tested on,
its score against the baseline (lower log-loss is better), and what following its UP signals would have earned after fees, GST and TDS.
- "BETTER than baseline" is needed before it is worth using.
- "alert level: none" means no profitable level was found, so NAXIS will not raise UP signals. That is an honest answer, not a bug.

The news model is skipped until you have collected weeks of news (it says so).

## 6. Approve a model (your decision)
```
python3 -m app.cli models
python3 -m app.cli approve 1
```
Replace 1 with the model number you choose. To undo later: `python3 -m app.cli rollback`.
(You can also do this with the buttons on the Learning page. It asks you to type APPROVE.)

## 7. Start NAXIS
```
./run.sh
```
If it says permission denied: `chmod +x run.sh` and try again. Then open Firefox at http://127.0.0.1:8000
Stop with Ctrl+C in the terminal. NAXIS never starts by itself.

While running it: checks all coins every 15 s (every 5 s if you hold a position), analyses the ~50 most liquid coins
every minute, downloads news every 10 minutes, judges old predictions, and makes a daily backup.

## 8. Using the dashboard
- **Home:** overview, chat assistant, news, alerts. Try typing: help, top, positions, accuracy, news, explain SOLUSDT
- **Market:** all USDT and INR coins. Click a heading to sort, click a row for the live chart.
- **Coin page:** candle chart (5-minute), averages, RSI, order book balance, prediction with reasons, news, and "Start watching".
- **Positions:** enter what you bought. NAXIS warns when it weakens, nears the stop, hits the stop, or slips from a profit peak,
  with the exact net result after fees, GST and TDS. Bad news (hack, ban, delisting, legal) on a held coin also raises an alert.
- **Predictions:** every prediction and what really happened, accuracy and calibration, model vs baseline.
- **Learning:** train, approve, reject, roll back.
- **Settings:** health, data problems, watchlist, Brain, backups.
Alerts show as pop-ups with a beep. Press "Enable desktop notifications" on the Alerts page for system pop-ups.
"Live" means a few seconds behind. Keep only one big chart open on this PC.

## 9. The Brain (optional local language model)
Only after step 3 says it is GOOD or OK. Run each line and wait for it to finish:
```
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2.5:0.5b
python3 -m app.cli benchmark qwen2.5:0.5b
```
The benchmark prints `tokens_per_sec`. Below about 2, answers are painfully slow: you can remove it with `sudo systemctl disable --now ollama`.
The Brain talks, helps with coding, explains predictions, and can give a second opinion ("Ask Brain" on a coin page).
Its opinions are scored like the model, and never create alerts. If it is off, everything else still works.

## 10. Backups and restore
```
python3 -m app.cli backup
ls backups
```
To restore (stop NAXIS first with Ctrl+C):
```
python3 -m app.cli restore backups/FILE_NAME.db
```
A safety copy of the current database is made automatically. Model files are in `models/`: copy that folder too.

## 11. Optional: Git history (nothing private is uploaded)
```
git init
git add .
git commit -m "NAXIS first version"
```
`.gitignore` already excludes your database, models, backups and logs. Do not push to GitHub unless you want to; if you do, use a private repository.

## 12. Honest limits
- No model predicts crypto reliably. NAXIS only claims what it measures on unseen data, and it shows the baseline beside it.
- To beat costs you need roughly 70% of +4%/-2% trades to win. Most simple models cannot. If none is profitable, NAXIS gives no UP signals.
- Prediction accuracy builds up over days: a prediction needs up to 60 minutes to be judged.
- Free news feeds can change address or fail. Failures are logged on Settings and never stop NAXIS.

## 13. Problems
- Page shows "waiting for data": wait 20 seconds; check the terminal for errors; check your internet.
- "STALE": CoinDCX data stopped arriving. Check Settings > Background jobs and Recent problems.
- Port busy: `NAXIS_PORT=8001 ./run.sh` then open port 8001.
- Logs: `tail -50 logs/naxis.log`

## 14. Phone app (Android)
The phone app is the same NAXIS packaged into an Android app (Python runs inside it). It has the same dashboard with a phone layout,
the stop-loss guard, news, predictions, and real phone notifications for alerts. There is no Brain (chat model) on the phone.

Build it with GitHub (no Android tools needed on your PC):
1. Push this folder to GitHub (section 15).
2. On GitHub open the repo > **Actions** > **Build NAXIS Android APK** > **Run workflow**. Wait about 10 minutes.
3. Open the finished run > **Artifacts** > download **naxis-apk** (a zip) > unzip it > `app-debug.apk`.
4. Send the APK to your phone (USB, Telegram saved messages, Drive). Tap it and allow "install unknown apps" when asked.
5. Open NAXIS. Allow notifications. The first start takes up to a minute.
6. For alerts to keep arriving: Phone Settings > Apps > NAXIS > Battery > **Unrestricted**.

On the phone NAXIS collects its own history (the first hour is empty) and its own database: it does not share data with your PC.
Use the Learning page's Train button once it has a few hours of data. Training on a phone takes several minutes.
If the GitHub build fails, open the failed run, copy the red error lines and send them to Claude.

## 15. Put it on GitHub
Nothing private is uploaded: `.gitignore` excludes your database, models, backups, logs and keys.
1. On github.com click **New repository**, name it `naxis`, choose **Private** (or Public if you want to share it), do NOT add a README, then **Create**.
2. Create a login token (GitHub no longer accepts your account password in the terminal): GitHub > your photo > Settings >
   Developer settings > Personal access tokens > Tokens (classic) > Generate new token > tick **repo** and **workflow** > copy it. Never share it.
3. In the terminal:
```
cd ~/NAXIS
git push -u origin main
```
Username: `Tech-Shadow456`. Password: paste the token (nothing shows while you paste; press Enter).
4. Share with a friend: repo Settings > Collaborators > add their GitHub name. They run `git clone https://github.com/Tech-Shadow456/naxis.git`
   and follow this README from section 2. Each person builds their own history. Add a LICENSE file if you want to say how others may use it.

## Disclaimer
NAXIS is an educational tool. It is not financial advice and it does not guarantee any profit. Crypto trading is risky and you can lose money.
Predictions are probabilities that can be wrong. NAXIS never places real orders. You are responsible for every trade and for your own taxes.

## 16. Coins with no exchange candles (live-price charts)
Many small coins (for example UAI, AKE) exist only on CoinDCX and no exchange offers their candles. For these NAXIS builds the chart from
live prices. It starts empty and fills in while NAXIS runs (on the phone: while the app is running). These charts have no volume and no
predictions; they are never used for training. Coins that Binance lists get full history, indicators and predictions.

## 17. Small coins
Most of your trading is in small coins, so NAXIS scans them too. Besides Binance it now also uses KuCoin and MEXC candles (many small coins are
listed there), and it checks that the price matches CoinDCX so a different coin with the same name is never used. Up to 40 small coins
(volume above about $20,000 a day, spread under 2.5%) are scanned in rotation. The Market page shows each coin's **Spread**: on small coins the
gap between buy and sell price can eat your profit on top of the 2.2% fees, so avoid coins with an orange spread.
Honest limits: the prediction model learns from the coins in your history, so run `python3 -m app.cli backfill` and `train` again to include small
coins. Small coins are more random and easier to manipulate, so judge the Predictions page and its accuracy record before trusting any signal.

## 18. Every coin is shown
The Market page lists every coin CoinDCX lists (about 950), including coins with no recent trade (price shown as a dash). To see why one coin has or has no chart or predictions run: `python3 -m app.cli coin QUSDT`

## 19. Momentum alerts (your bot, built in)
Open the **Momentum** page. NAXIS checks every coin about every 15 seconds and sends a phone alert when a coin matches one of your rules:
+2.5% in 1 minute, +2% in 5 minutes, +5% in 10 minutes, +8% in 15 minutes, or three 5-minute steps in a row of at least +1% each.
You can change every number on that page. How it works:
- There is NO cooldown and NO filter by default, as you asked: a coin that keeps rising alerts on every check (about every 15 seconds). If several rules match at once you get only the strongest. If it gets too noisy, open the Momentum page and set a cooldown (for example 15 minutes) or a minimum volume or maximum spread. 0 means off.
- Each alert says what you would still need to gain (about 2.2%) to cover fees and TDS.
- Every alert is saved and judged after up to 60 minutes: did it reach +4% before -2%? The Momentum page shows each rule's real win rate and average net result.
After a restart the first 15 minutes have no price history, so the 15-minute rules start working after that. INR pairs are off by default because they duplicate the USDT ones.

## 20. Charts and the new look
Open any coin. Buttons above the chart switch indicators on and off: EMA 9/21/50, VWAP (needs volume, so not for live-price-only coins), Bollinger Bands, Volume, RSI, MACD and ATR. Your choices are remembered.
- Two fingers apart or together, left-right: zoom the candles in or out.
- Two fingers up-down: make the chart taller or shorter. The - and + buttons do the same.
- One finger: drag to move through time. Tap: crosshair with the candle's numbers. Double tap or Reset: back to normal.
- On a computer: drag, mouse wheel to zoom, hover for the crosshair.
Up to 300 candles (25 hours) are shown; a coin opened for the first time loads about 200 (17 hours). The new app icon, coin avatars and the profile picture (tap the circle at the top right: photo, colour, name) are also in this version. After installing the new APK the home-screen icon changes.

## 21. Risk warnings on momentum alerts
NAXIS no longer hides coins that look fake. The alert is still sent, but it starts with "⚠️ RISKY" and the message says why. Reasons it checks:
- very low trading volume (default under $20,000 a day);
- a wide buy/sell gap (default over 2.5%);
- a last price far from the current buy/sell prices (an old or odd trade);
- most of the rise coming from a single price update on a thin coin (often one trade);
- no buy/sell quotes at all.
Change the limits, or turn the warning off, on the Momentum page. That page also compares risky and normal alerts, so you can see whether the warnings really point at coins that fail more often. (There is still an optional HIDE setting, off by default, if you ever want those coins skipped.)

## 22. Mute button and compact pop-ups
- On the Momentum page the top card has a **Mute** button. Muted means: no pop-ups and no phone notifications for momentum alerts. They are still detected, saved and judged, and they stay in the Alerts list, already marked as read. Press **Turn on** there to get notified again. Other alerts (stop-loss, news) are not affected.
- Every momentum pop-up also has a **Mute momentum alerts** button, so you can stop the flood at the moment it annoys you.
- Pop-ups are small and sit at the top. At most 3 show at once, they disappear after 7 seconds, and if many alerts arrive together you get one summary pop-up. Phone notifications do the same: more than 3 new alerts in one check become one summary notification.

## 22. Pop-ups, mute and sliding
- In-app pop-ups are small now: at most 3 on screen, and if many alerts arrive at once you get one summary pop-up instead of a wall of cards. Slide a pop-up left or right to dismiss it, or tap it.
- Every momentum pop-up has a "Mute momentum alerts" button. The Momentum page has a big Mute / Turn on bar at the top. While muted, momentum alerts are still detected, saved and judged (see the Momentum page and the Alerts list), but they make no pop-up, no beep and no phone notification. Other alerts (stop-loss, news) are not affected.
- On the phone, more than 3 new alerts in one check become a single summary notification. Phone notifications can be swiped away as usual.

## 23. Order book, flow predictions and the new dashboard
**Order book (coin page).** Under the chart you see who is buying and who is selling right now:
- **Buyers** (waiting to buy) and **Sellers** (waiting to sell) as two lists, each with price, quantity (in coins) and total value, with a bar showing size. Switch between "Best price first" and "Largest quantity first", and show 12 or 25 levels. Big orders ("walls") are marked 🧱.
- A **depth chart**, a **buy/sell pressure meter**, the spread, how much money waits within 1% of the price, how thin or deep the book is, and what a $100, $1,000 or $5,000 trade would cost in slippage.
- Plain-English notes under "What this means". It refreshes every 4 seconds. Works for CoinDCX, Binance, MEXC and KuCoin coins.

**Flow prediction.** NAXIS now saves a second prediction next to the model's, called **flow**: the model's probability nudged by the order book (buyers vs sellers, walls, spread, thin book) and by momentum (rising with buyers backing it = up a little; rising while sellers stack up, or already up 8% in 15 minutes = down a little). The nudge is small and bounded. Both are judged by the same +4% before -2% test, and the Predictions page shows them side by side, so you will see with real results whether the order book and momentum add anything. Momentum alerts also show the order-book split and warn when sellers dominate it.

**Dashboard.** Home has market breadth, 24h volume, momentum counts, a heatmap of the top 40 coins and a live momentum feed. Market has a 20-minute sparkline and a buyers-vs-sellers bar for every coin. Coin pages have a row of key numbers (volume, spread, RSI, candle size, trend, buyers in book).

## 24. NAXIS for PC (Windows, Linux, Mac) from the GitHub Actions tab
The same NAXIS runs on your phone and on a PC. Build the PC version in GitHub: open your repository, tab **Actions**, workflow **Build NAXIS for PC**, button **Run workflow** (it also runs by itself after each push). When the run turns green, scroll to **Artifacts** at the bottom and download:
- **naxis-windows**: `NAXIS.exe`. Double-click it. A black window opens (leave it open) and your browser shows NAXIS. Windows may say "Windows protected your PC": click **More info**, then **Run anyway**. Close the black window to stop NAXIS.
- **naxis-linux** / **naxis-mac**: a `.tar.gz`. Extract it, then in a terminal in that folder run `./NAXIS` (if needed first `chmod +x NAXIS`; on a Mac also run `xattr -dr com.apple.quarantine NAXIS` once). The Mac build is for Apple Silicon Macs.
- **naxis-portable**: plain files, no program to trust. Needs Python 3 on the PC. Unzip, then double-click `run.bat` (Windows) or run `./run.sh` (Linux/Mac). Use this if an antivirus blocks `NAXIS.exe`.

Good to know:
- NAXIS keeps its data in a folder **NAXIS_data** next to the program. Move or back up that folder to keep your history.
- The phone app and the PC version each have their **own** data. You can run both whenever you like. To copy history from one to the other, run `backup` on one (`NAXIS.exe backup`, or the phone's backups), and `restore FILE` on the other.
- Other commands work through the program too: `NAXIS.exe backfill 30`, `NAXIS.exe train`, `NAXIS.exe models`, `NAXIS.exe approve 1`, `NAXIS.exe diagnose`. A new PC copy starts with no history: run `backfill` and `train` once if you want predictions there (momentum alerts and the order book work straight away).
- If NAXIS is already open and you start it again, it simply opens the existing one in your browser. If port 8000 is busy it uses 8001, 8002 and so on.
- NAXIS only listens on this PC. Nothing outside can open it, and it never trades.
- The build checks itself: after building, GitHub starts the finished program with `--selftest` and fails the run if a page is missing.

## 25. Trading-app upgrade: charts, heatmap, alarms, rupees, light and dark mode
**Charts (open any coin).** Time frames 1m, 5m, 15m, 30m, 1h, 4h, 1D, 1W (bigger frames come from the exchange; if it cannot supply one, NAXIS builds it from your saved 5-minute candles and says so). Chart types: Candles, Heikin Ashi, Bars, Line, Area. The **ƒx Indicators** button switches Volume, EMA, VWAP, Bollinger, RSI, MACD and ATR on and off, and Grid lines. Only volume is on at first, so the chart is clean. **Drawing tools:** trend line, horizontal line, vertical line, rectangle, Fibonacci, text note, measure (price change, % and time between two points). Pick a colour, draw by dragging (one tap for lines and notes). Tap a drawing to select it, drag its dots to change it, 🗑 deletes it, ↶ undoes, Clear removes all. Drawings are saved per coin and stay in place when you change time frame. ⛶ opens full screen. Two fingers left-right zoom, up-down change height.
**Price alarms.** On a coin press **🔔 Alarm** (or the 🔔 chart tool, then tap a price level) and enter a price. You are alerted (pop-up and phone notification) when the price reaches or crosses it, **rising or falling**; "Auto" picks the direction. Alarm lines show on the chart. All alarms are on the **Price alarms** page. They are checked every price update while NAXIS runs.
**Heatmap page.** All coins as tiles, sorted by price change: biggest gain first or biggest loss first, 24-hour or last 20 minutes, USDT / INR / all coins, top 30 to all.
**₹ / $ button (top bar).** Converts every USDT price, volume, chart, order book and alert text to rupees using CoinDCX's own USDT/INR price. No other price source is used. It only changes how things are shown. New alerts, including phone notifications, are written in rupees while it is on.
**Light and dark mode (🌙 / ☀️ in the top bar).** Starts with your phone or PC setting and remembers your choice. Charts, order book, heatmap and everything else follow it.
**Layout.** Phones get a bottom bar (Home, Market, Heatmap, Momentum, More) and a More sheet with everything else plus the theme and currency switches. PCs get a grouped sidebar.
NAXIS does not place real orders: it has no exchange keys and never trades. Use your exchange app to trade; NAXIS watches, alerts and tracks.

## 26. Installing the phone app (APK) and updating it
1. On GitHub open **Actions**, then **Build NAXIS Android APK**, then the newest green run. Download **naxis-apk** at the bottom, unzip it and open `app-debug.apk` on your phone (allow "install unknown apps" for your browser or files app when asked).
2. **One time only:** this version is signed with a fixed key. If your phone already has an older NAXIS (signed with a random key from an earlier build) Android says the app conflicts. Uninstall the old NAXIS first, then install the new one. The old app's saved history on the phone is deleted by Android when you uninstall, and it fills up again as NAXIS runs (run `backfill`/`train` again if you use predictions).
3. From now on every new APK installs straight over the old one and keeps your data.

## 27. No terminal needed
Phone app and PC program: just open them. Everything is set up from screens. For predictions, open **Learning**, press **1. Download history** (about a minute, once), then **2. Train and compare models**, then **Approve** a model that beats the baseline. Alerts, charts, order book, heatmap and price alarms work without any of that.

## 28. One-screen layout, Portfolio, history and zoom
- **No page scrolling:** Home, Coin, Market and Heatmap fit the screen on a phone (portrait) and on a PC. Long lists scroll inside their own box. Home and Coin use **tabs** (Momentum / Alerts / News / Assistant / Overview, and Order book / Alarms / Stats / Analysis / News). On the Coin page the chart fills the space; ✏️ shows or hides the drawing tools to give the chart more room.
- **Coin card:** price, a small trend line, a **score ring** (NAXIS's 0-100 score for the coin) and quick facts (trend, RSI, volume, order-book split, 1-hour change), with 🔔 alarm, ☆ watch and 🧠 brain buttons.
- **Portfolio page** (More, then Portfolio): add what you bought (coin, buy price, quantity, **the date you bought**, stop, target, note). It shows invested, value now, open profit/loss, realized profit/loss, total and win rate, a **profit and loss history curve**, a block **by asset**, and a full history table (open and closed). Press **Sell** on a row to record the sale, 🗑 twice to delete a mistake. All amounts follow the ₹ / $ button.
- **Alarm history:** the Price alarms page keeps every alarm that was hit or cancelled, with a count and a Clear history button.
- **Refresh button** (⟳ in the top bar): reloads the data now. More, then **Reload app** loads the newest version of the app itself.
- **Zoom the whole app:** pinch with two fingers anywhere outside the chart, or use A− / A+ / Reset in the More sheet (75% to 135%). Your size is remembered. On the chart, two fingers still zoom the candles.

## 29. Final version: order flow, setups, lab, safety and polish
- **Setup tab (coin page):** a Go / Caution / Avoid light, a 0-100 setup score and an 11-point checklist (trend, 1-hour trend, momentum, order book, real buying vs selling, volume, liquidity zones, spread, market mood, RSI, plan after fees), plus a plan with entry, stop and two targets with fees counted. It is a checklist, not a prediction. Home, Setups ranks the biggest coins.
- **Order flow tab:** real trades split into buyer-started and seller-started, volume delta over 5, 15 and 60 minutes, large-trade alerts, order book wall history (a wall that vanishes while price stays away is flagged as likely fake). NAXIS watches your positions, alarm coins, fresh momentum coins, your watchlist, the coin you have open, and then rotates through every other liquid-enough coin, not just a top handful (a few more coins every 10 seconds, so a quiet coin's turn takes longer to come back around but nothing tradeable is permanently skipped). Chart: ƒx adds **Liquidity zones + sweeps** (24h high/low, swing highs and lows, equal highs and lows, round numbers, with ▲ ▼ marks on sweeps) and **Volume delta (CVD)**. Sweeps, large trades and pulled walls appear in Home, Activity, and alert you for watched coins.
- **Market mood** (Home tile and ticker tape): risk-on, risk-off, quiet or mixed, from Bitcoin and market breadth. A falling Bitcoin caps a setup at Caution.
- **Scanner:** pick conditions (24h change, volume, spread, RSI, volume vs normal, buyers in book, NAXIS score, 5-minute gain, trend), run, save, and get an alert when a new coin starts matching.
- **Lab:** **Backtest** (momentum rule, sweep reclaim, oversold bounce) replays saved candles with the +4% before -2% test and fees; **Auto paper account** follows your chosen signals with proper risk sizing; **Calibration** checks whether NAXIS's percentages are honest.
- **Compare:** coins on one chart plus correlation with Bitcoin.
- **Safe play:** daily loss limit and max open positions (Settings, Safe play) force AVOID and warn. Trade journal (📝 in Portfolio) shows which kind of trade works for you.
- **Alerts:** quiet hours, muted coins, daily summary, optional Telegram (Settings). Alarms stay loud. Smarter price alarms: stays beyond a price for N minutes, moves X% either way, trailing (falls X% from its high).
- **Privacy:** hide amounts (👁) and an optional PIN lock. A stale-data banner appears if prices stop updating.
- **Look:** animated opening screen, new logo and app icon (install the new APK to see the icon), ticker tape, light and dark mode, one-screen layouts.
- **Removed:** the chat assistant, the Brain button and its settings card.
Open interest and funding rate need an outside data source and are not included.

## 30. NAXIS Trader: the autonomous paper trader (More, then Trader)
An AI that practises on paper by itself, all day, and learns from what happened. It is a statistics engine with readable rules, not a mystery box, and it never places an order or touches your money.
- **Observe:** every 10 minutes it saves what it sees for the top coins (trend, order flow, zones, market mood, time of day...). **Judge:** each observation is followed to see whether it reached +4% before -2% in 1 hour, or +8% before -4% in 4 hours, fees counted.
- **Learn:** every hour it searches for combinations of up to 3 conditions that won clearly more than chance. A rule is trusted only if it was profitable with high confidence on older data AND still profitable on newer data it never used to find the rule. Most of the time nothing passes. That is an honest answer: fees (about 2.2%) and India's 30% tax on gains make most patterns worthless.
- **Trade on paper:** its own wallet follows trusted rules with risk-based sizing, stops and targets, and it stays out when Bitcoin is falling or prices are stale.
- **Exam:** you set the pass marks (trades, days, profit factor, biggest drop, edge over random entries, recent profit, works in more than one market mood). Nothing is sent to you until every mark is met AND you press **Approve**.
- **After approval:** you get 🤖 BUY and SELL notifications. A BUY says what to buy, how much with YOUR budget and risk (set in Trader, Settings), the stop, the target and why. A SELL says when to close (target, stop or time). While it holds a trade the page shows HOLD / WAIT, and WAIT when nothing matches. Press **I bought this** to record your real trade in Portfolio and compare your results with the paper trader. SELL and status notifications stay loud in quiet hours.
- **It pauses itself** if its live results fall apart, and tells you. You can turn signals off any time.
- Expect weeks, not days, before it has enough judged trades for the exam. Learning from the past can still find patterns that do not repeat. Start small if you follow it.

## 31. Quiet sounds, Notifications page, DeepDOM and icebergs, green glass look
- **No more beeping.** The sharp 880 Hz beep is gone. In-app sound is OFF by default; you can choose a very soft chime. Phone notifications use three gentle channels (soft sound with your own phone tone, vibrate only, silent) and play at most one sound or buzz every 30 seconds, so several alerts in a row can never sound like a countdown. An optional gentle opening sound is OFF by default. Choose all of this in Notifications.
- **Notifications page** (More, then Notifications): every kind of alert (price alarms, risk guard, Trader BUY / SELL / status, momentum, prediction signals, scanner, news, sweeps, fake walls, large trades, icebergs, daily summary) can be Loud, Silent (saved in Alerts without a pop-up or sound) or Off. **Focus mode** makes only the coins you hold, watch, set alarms on or pin make noise, and silences the rest. Presets: Everything loud, Only my coins, Everything silent. Momentum signals are still tracked and judged even when their alerts are off. The momentum cooldown setting is untouched.
- **DeepDOM** (coin page, Order flow tab, and ƒx on the chart): order book depth over time as a heatmap (brighter green = more buyers waiting, brighter red = more sellers), real trades as dots, trading volume by price, and the current depth ladder on the chart. **Icebergs:** a 🧊 line marks a suspected hidden big order: trades keep hitting one price for many times more value than that level ever showed, and it still holds (hidden buyer on the bid side, hidden seller on the ask side). It is an inference from public data polled every few seconds, a clue and not proof, and a fast refilling order can be missed.
- **Green glass theme:** dark and day mode are now green and translucent. Chart zone labels are limited to the nearest few to keep charts clean.
- **NAXIS Trader learns more carefully:** observations of the same coin no longer count as separate cases, a rule must appear in at least 6 coins on at least 3 days, the statistics are stricter, and every newly found rule starts on probation: it may trade only after winning on 20 new cases it never saw. At most 2 open paper trades per rule.

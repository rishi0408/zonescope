# ZoneScope

A live NSE F&O toolkit: a whole-market overview with option-implied ranges, option
chains, strike OI and straddle charts, futures positioning, strength against NIFTY,
stock screens, a one-page stock check, the top-5 order book, and an order-block and
liquidity board. It ranks every F&O stock by clean intraday strength every
few seconds, shows the 20 strongest on each side, picks the best three per side, and draws
each stock's order block, the level where the setup is wrong, and the liquidity ahead on a
5-minute chart.

Read-only: it never places, changes or cancels orders.

**Live demo:** https://zonescope-2hsj.onrender.com (synthetic market replay; the free server
sleeps when idle, so the first visit can take about a minute).

Pages, in the menu on the left (a menu button on phones):

- **Overview** (`#overview`, the home page): NIFTY 50, NIFTY BANK, FIN NIFTY, MIDCAP SELECT
  and India VIX with a 5-minute sparkline and day range; the **Risk Dial**, a 0–100 reading
  of how hard traders are leaning into risk (advancing stocks, stocks above VWAP, NIFTY's
  move against its usual range, the VIX change and bullish futures build-up, each shown);
  breadth; the **Implied range** for NIFTY and BANK NIFTY from their option chains (forward,
  ATM IV, straddle, today's and to-expiry ±1 standard deviation, PCR, max pain, call and
  put walls); the **Money Map**, a treemap of sectors and stocks sized by turnover and
  coloured by price or futures OI change; top gainers, losers and most traded; and the next
  expiries and holiday.
- **Calendar** (`#calendar`): this month and next with expiries (from the exchange's
  contract list) and NSE holidays.
- **Option Chain** (`#chain/NIFTY`): any index or F&O stock and expiry. Spot, ATM IV, PCR,
  max pain, call and put walls, the ATM straddle and the expected move; open interest (or
  today's change in it) by strike as a bar chart; and the chain itself with OI, change in
  OI, volume, IV and price, or delta, gamma, theta and vega. In-the-money cells are shaded,
  the at-the-money strike is boxed and a line marks the spot price.
- **Strike OI** (`#strikes/NIFTY`): the ATM straddle premium and its implied volatility
  through the day (the ATM strike is picked again at every bar, so the line follows the
  price), the underlying, calls against puts, and how open interest moved at each of the
  nine strikes around the price. Built from each contract's own 5-minute candles, which
  carry open interest.
- **Futures** (`#futures`): every F&O stock's price change against its near-month futures
  OI change, as a four-quadrant scatter (long build-up, short covering, short build-up, long
  unwinding); counts of each, a sector table with a bullish-minus-bearish tilt, the biggest
  movers of each kind, a sortable table with the futures basis and money added, and one
  stock's price and OI through the day.
- **Strength** (`#strength`): every F&O stock's return against NIFTY over 1 day, 1 week, 1,
  3 and 6 months and a year, and a 1–99 strength score (a weighted blend of the 1-week to
  1-year excess returns, ranked across the list). A map puts each stock on 3-month against 1-month
  excess return, sorting them into Strong, Fading, Recovering and Weak; sector averages and
  the four other indices sit beside it. Switch between return against NIFTY and the stock's
  own return.
- **Screens** (`#screens/basis`): five lists of every F&O stock, each sortable and filterable.
  **Futures basis**: the near-month premium or discount to spot, its yearly rate, a rough
  fair value and the gap to it, with the OI build-up. **RSI**: 14-period RSI on 5-minute,
  15-minute, hourly and daily closes side by side. **Trend**: the 20- and 50-day averages against the
  200-day, MACD, and recent golden or death crosses. **Breakouts**: 20-day and 52-week highs and lows,
  the opening range and volume against normal. **Quiet Stocks**: stocks in their tightest band, range
  and ATR of the last few months, ranked by how coiled they are.
- **Stock** (`#stock/RELIANCE`): one stock on one page. The quote, the 52-week range and
  returns, daily and intraday charts with their averages and VWAP, RSI by timeframe, MACD,
  strength against NIFTY as a line, and a nine-point check (VWAP, the 20-day average, 50
  against 200 days, daily RSI and MACD, NIFTY, the 20-day range, futures and the order book)
  that says which way each reading leans.
- **Order Book** (`#book/RELIANCE`): the top 5 bid and ask levels with orders, the buy and
  sell quantity waiting in the whole book, the spread, the distance to the price band, and
  how the buyers' share moved while the page was open; next to it, today's volume at each
  price with the point of control and value area. Only 5 levels are published, so deeper
  orders are not shown.
- **Board**: market picture, the bullish and bearish boards, the selected stock's chart with
  its order blocks and levels, and sector flow.
- **Funnel** (`#funnel`): every stock's move through the session as a line, flowing into
  ranked tiers of contenders (13–20, 8–12, 4–7, top 3) with a volume-at-price profile each,
  and ending in setup cards with a mini chart, zone, levels and a 0–99 setup score. Filter by
  side and sector, sort by setup score, clean strength, conviction or biggest move. Hover
  (or tap) any stock for its five order-flow checks and order-block details. Click to open
  its chart on the Board.

## Start it

Needs Python 3.10 or newer (https://www.python.org/downloads/; on Windows tick
"Add python.exe to PATH") and internet for the first run.

- **Mac:** double-click `start.command`. The first time, macOS may say it's from an
  unidentified developer: right-click it, choose **Open**, then **Open** again.
- **Windows:** double-click `start.bat`.

The first run installs ZoneScope's packages (about a minute). Then it opens
http://127.0.0.1:8010 in your browser. Keep the window open while you use it; close it to stop.

Without a broker connected it runs the **demo**: a synthetic market of ~240 F&O names
replayed at 20× speed from 10:00. Click **Connect Upstox** for real data (below).

From a terminal instead: `python3 -m venv .venv`, `.venv/bin/pip install -r requirements.txt`,
`.venv/bin/python -m app`.

## Use it from your phone or other computers on your Wi-Fi

No cloud: other devices connect straight to the computer running ZoneScope.

1. In `.env` (copy `.env.example` if you don't have one) set
   `HOST=0.0.0.0` and pick a password: `SHARE_PASSWORD=something-long`.
2. Start ZoneScope. The window shows the address to use, for example
   `On your Wi-Fi: http://192.168.1.20:8010`.
3. On the phone or laptop (same Wi-Fi), open that address and enter the password
   (any user name).

- macOS may ask whether Python can accept incoming connections: click **Allow**.
- Other devices can view everything but cannot connect a broker or change the data
  source, and never see your token. Only the computer running ZoneScope can.
- The computer must stay awake and on the same network. The address can change when the
  router hands out a new one; the window always shows the current one.
- Without `SHARE_PASSWORD`, anyone on that network can view the board. Set one on shared
  or public Wi-Fi.

## Give someone their own copy

Send them the project **without your `.env`** (it holds your token), `.venv` or `.cache`.
They unzip it, double-click the launcher, click **Connect Upstox** and paste **their own**
Upstox token. Market data from your Upstox account is licensed for your own use, so
each person should use their own account rather than yours.

## Run it as a website (everyone logs in with Upstox)

Set `SITE_MODE=public` and ZoneScope becomes a website:

- Visitors see the demo board straight away, with a **Log in with Upstox** button.
- Logging in takes them to Upstox's own login page. ZoneScope never sees their password or OTP.
- Each logged-in person gets **a board of their own**, filled with their own Upstox login.
  Nobody sees data fetched with someone else's account, and your own token in `.env` is
  never used.
- Logins last until 3:30 AM IST (Upstox's rule) or until the person clicks **Log out**,
  which also ends the session at Upstox.

### 1. Create an Upstox app

1. Go to https://account.upstox.com/developer/apps and create a new app.
2. Set its **Redirect URL** to your site's address plus `/auth/upstox/callback`, for example
   `https://zonescope.example.com/auth/upstox/callback`. It must match exactly: same
   `https`, no trailing slash.
3. Note the app's **API key** and **API secret**.

**Who can log in:** a standard Upstox app lets **only the account that created it** log in.
To let everyone log in, Upstox has to approve a **multi-client (Business) app**: apply at
https://upstox.com/uplink/business-trading-api/ or write to api@upstox.com. Upstox has
asked applicants for their company name, what the product does and a demo link, and may
require agreements and exchange approval. Until then the site works for you and shows
everyone else the demo.

### 2. Host it

GitHub keeps the code, but it can't run Python, so the site needs a host that runs
containers.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/rishi0408/zonescope)

The button sets up ZoneScope on [Render](https://render.com) from `render.yaml`: the free
plan in Singapore. To redeploy by itself after each push (once the tests pass), connect
Render's GitHub app to the repository (Render → Account Settings → Git Providers);
otherwise click **Manual Deploy → Deploy latest commit** after a change. The free plan sleeps
after 15 minutes without visitors and takes about a minute to wake; switch `plan` to
`starter` (always on) once other people log in. Then add the Upstox secrets below in the
service's **Environment** tab.

Other hosts work too (Railway, Fly.io, Google Cloud Run, or any small Linux server with
Docker): the included `Dockerfile` runs on all of them.

1. Point the host at your GitHub repository; it builds the `Dockerfile`.
2. Add these as **secret environment variables** on the host (never commit them):

   | Variable | Value |
   |---|---|
   | `UPSTOX_API_KEY` | your app's API key |
   | `UPSTOX_API_SECRET` | your app's API secret |
   | `UPSTOX_REDIRECT_URI` | the exact redirect URL from step 1 |
   | `SHARE_PASSWORD` | optional: asks every visitor for a password while you test |
   | `MAX_USERS` | optional: live boards at once, default 10 |

   The `Dockerfile` already sets `SITE_MODE=public`, `HOST=0.0.0.0` and `PORT=8010`
   (most hosts override `PORT` themselves).
3. Use an **always-on** instance. Free tiers that sleep when nobody visits stop the live
   boards. The host provides HTTPS; Upstox login needs it.
4. Open your address, click **Log in with Upstox**, and check that your live board loads
   (about 2 minutes the first time each day).

To try public mode on your own computer first: in `.env` set `SITE_MODE=public`, the
three `UPSTOX_*` app values, and `UPSTOX_REDIRECT_URI=http://127.0.0.1:8010/auth/upstox/callback`
(add the same URL to your Upstox app), then start ZoneScope.

### How it keeps logins safe

- A login made this way is a full Upstox session, not the read-only Analytics Token.
  ZoneScope only ever sends read (GET) requests for market data, but treat the server
  as sensitive.
- Login tokens stay in the server's memory only: never written to disk, logged, or sent
  to the browser. The browser gets a random session cookie (`HttpOnly`, `Secure`,
  `SameSite=Lax`). A restart logs everyone out.
- Login uses OAuth with a `state` check tied to the browser, so a forged login link is refused.
- Pages are served with a strict Content Security Policy and can't be framed.
- A board nobody has open for `IDLE_MINUTES` (default 20) stops polling Upstox and
  restarts when its owner comes back. `MAX_USERS` caps live boards; past it, new
  logins see "ZoneScope is full" and keep the demo.
- Each person's quote polling and candle downloads count against **their own** Upstox
  rate limits (Upstox applies limits per user).

## Put it on GitHub

`.gitignore` keeps `.env` (your token and keys), `.venv` and `.cache` out of git. Check
before your first push:

```bash
git status --ignored
```

`.env` must be listed under "Ignored files". GitHub Actions runs the tests on every push
(`.github/workflows/tests.yml`). The code is under the MIT licence (`LICENSE`).

## Live data with Upstox (free)

Needs an Upstox account. Upstox's data APIs are free, and the **Analytics Token** is
read-only (it cannot place or change orders) and valid for a year, so there is no daily
login.

1. Go to https://account.upstox.com/developer/apps#analytics, open the **Analytics** tab,
   click **Generate Token**, confirm, and copy the token with the copy icon.
2. In ZoneScope, click **Connect Upstox** at the top, paste the token and click **Connect**.
   ZoneScope checks it with Upstox, saves it in `.env` (readable only by your user) and
   switches to live data without a restart. Later starts reconnect by themselves.

On first start of the day it downloads Upstox's public instrument list (about 2 MB) and
picks every stock with NSE futures, the five indices and every option underlying's
expiries and lot size (parsed once per day and shared by every board on the website, since
it holds no one's data), then loads daily candles, futures OI and today's 5-minute candles
at 5 requests/s. That takes about 2 minutes for ~218 stocks, and the board
fills in as stocks load. Daily data is cached per session, so restarts are faster.
While the market is open it polls quotes every 5 seconds and refreshes the exchange's
5-minute candles after each close. Each Upstox API allows 2,000 calls per 30 minutes, and
ZoneScope stays well under that: each board keeps its own count per API and uses at most
80% of each limit, and after a "too many requests" reply it leaves that API alone for a
minute. Option chains are fetched only while someone is looking at them (at most every 20
seconds while the market is open), at most 6 per board; a broken or empty chain never
replaces the last good one. Strike OI fetches 5-minute candles for the 18 contracts
around the price (9 strikes, calls and puts) once after each 5-minute bar closes, for at
most 2 underlyings per board, and only while someone has the page open. For a session
that has closed, Upstox publishes the 5-minute option candles some hours later; until
then ZoneScope uses its 30-minute candles and says so. Futures OI through the day is
sampled from the quotes ZoneScope already polls, so it adds no calls.

The Stocks pages add little. Daily candles cover 400 days in the same one call per stock
(only the last 80 bars stay in memory, plus the 52-week high, low and averages). Once per
session, after the board has loaded, ZoneScope fetches each stock's 5-minute candles for
the last two weeks, 4 stocks at a time and never while a bar refresh is due: about 220
calls in all, cached on disk for the rest of the day; they feed the 15-minute and hourly
RSI. The order book and price band come in the quotes it already polls.

## Live data with Kite Connect (paid)

0. Install the Kite package: `.venv/bin/pip install -r requirements-kite.txt`.
1. Create an app at https://developers.kite.trade (Kite Connect is a paid subscription;
   check the site for current pricing). Set the app's redirect URL to
   `http://127.0.0.1:8010/auth/kite/callback`.
2. `cp .env.example .env`, set `MARKET_MODE=kite`, `KITE_API_KEY` and `KITE_API_SECRET`.
3. Run `.venv/bin/python -m app`, open the page and click **Log in to Kite**.
   The access token is saved in `.cache/kite_token.json` (file mode 600) and expires
   around 06:00 IST every day, so you log in once each morning.

On first start it loads history for every stock at 2.5 requests/s (Kite allows 3/s):
daily candles, today's 5-minute candles and the nearest future's OI, about 3 calls per
stock, so roughly 4–5 minutes for ~210 stocks. The header shows `History n/N` and the board
fills in as stocks load. Daily candles are cached per session in `.cache/daily/`.
After that, KiteTicker (FULL mode) streams price, volume, VWAP and OI, and ticks build the
5-minute bars; FULL mode also carries the top-5 order book. Kite mode has no
earlier-session 15-minute and hourly closes, so those RSI columns wait for today's bars.
Outside market hours it shows the last session. If it is running at 09:15,
it rolls the previous session into history and starts the new one with no new downloads.

Keep it bound to `127.0.0.1`. Your Kite data is licensed for your own use. Serving it to
other people, paid or not, needs an exchange data licence or an authorised data vendor.

## How the board works

| Stage | Rule |
|---|---|
| Stocks | Every underlying with an NFO stock future (index futures excluded). OI comes from the nearest future that doesn't expire today. |
| ADR | Mean (high − low) / open over the last 50 sessions. Days above 3× the median are clipped. Measured per day, so splits don't distort it. |
| Strength | `(price / open − 1) / ADR × efficiency`. Efficiency = net move ÷ distance travelled over 5-minute closes since 09:20 (1 = straight line, ~0 = chop). |
| Side and rank | Positive strength is bullish, negative is bearish. `p` is the percentile against the whole board. Each side shows its top 20 (`BOARD_SIZE`). |
| Break of structure | After the first 15 minutes, a 5-minute **close** beyond a confirmed swing high/low (2 bars each side) or beyond the opening range. |
| Order block | The last opposite-colour candle at the turn before that break. The move must leave a fair-value gap or close at least one average 5-minute bar beyond the block. A slow drift doesn't count. |
| Block life | Retests are counted. A 5-minute close through the far side breaks it. Earlier blocks stay on the chart where they happened. |
| Levels | **Z** = middle of the block. **Stop** = just beyond the far side (0.06% buffer). **T1/T2** = next unbroken swing highs/lows, day high/low, previous-day high/low or opposing blocks. If none are in range they are projected from ADR and marked `*`. **L1–L3** (amber) = levels on the way back: unbroken swings, day open, unfilled gap, older blocks. |
| R:R | `(T2 − Z) / (Z − Stop)`, mirrored for bearish setups. |
| Picks | Top 3 per side (`PICKS`) that have an intact block, at most 2 per sector (`SECTOR_CAP`), excluding event risk (a fall ≥ 2.5 ADR, `EVENT_RISK_ADR`). The RULE chip says why a stock is or isn't picked. |
| OI build-up | Price vs previous close × OI vs previous session: long build-up, short build-up, short covering, long unwinding. |
| Alignment | Four checks: in the top 20, sector average on the same side, breadth on the same side, price on the right side of VWAP. |
| Conviction | 0–99: 45% rank, 20% efficiency, 10% each for VWAP, OI build-up and sector, 5% breadth. |
| Volume at price | Each 5-minute bar's volume spread over the prices it covered (24 bins). **POC** = busiest price; **value area** = the band around it holding 70% of volume. |
| Buy share, delta | Estimated from candles: a bar's buying share is where it closed within its range (at the high = all buying). Delta = buying minus selling value, in ₹ crore. Not trade-by-trade data. |
| Order-flow checks | Price vs VWAP, price vs POC, buy share, volume delta, order book (bid share of resting quantity, from Upstox or Kite quotes). Each leans bullish, bearish or flat; one the source can't supply is "unknown" and left out of the count. |
| Setup score | 0–99: 50% conviction, 35% share of known checks agreeing with the side, 15% block quality (untested and within 1.5 ATR is best). |

## Project layout

```
app/
  engine.py        strength, swings, order blocks, levels, board (pure functions)
  market.py        Overview readings: Risk Dial, breadth, leaders, Money Map
  positioning.py   Futures page: build-up per stock, sector totals and tilt
  stocks.py        Strength, Screens, Stock and Order Book pages (cached per update)
  indicators.py    EMA, RSI, MACD, ATR, realised volatility, 52-week stats, breakouts, quiet score
  options_math.py  Black-76 prices, greeks, implied volatility, PCR, max pain, implied range
  instruments.py   the day's instrument list, parsed once and shared (universe, indices, expiries)
  store.py         shared market state, runs the engine, builds snapshots
  bars.py          5-minute bars from ticks, merged with downloaded history
  market_time.py   IST session clock and NSE holidays (data/holidays.json)
  universe.py      sector map (unknown symbols show as Others)
  feeds/demo.py    synthetic market (stocks, five indices)
  feeds/demo_market.py  synthetic option chains and expiries for the demo
  feeds/chains.py  option chains per board: fetched on demand, cached, checked
  feeds/strikes.py strike OI and the moving ATM straddle and IV from option candles, per board
  feeds/budget.py  per-board share of Upstox's rate limits
  feeds/upstox.py  Upstox quotes + candles (read-only Analytics Token)
  feeds/kite.py    Kite Connect history + KiteTicker
  server.py        FastAPI: page, /api/snapshot, /api/stock/{sym}, /api/market, /api/calendar,
                   /api/options/underlyings, /api/options/expiries, /api/options/chain,
                   /api/options/strike-oi, /api/futures/positioning, /api/stocks/strength,
                   /api/screens/{name}, /api/stock/{sym}/sheet, /api/stock/{sym}/depth,
                   /api/stream (SSE), logins
  boards.py        one board per data source; on the website, one per logged-in person
  upstox_login.py  Log in with Upstox (OAuth) for the website
static/            index.html, css/, js/router.js (pages and menu), js/app.js (Board), js/funnel.js,
                   js/chart.js (canvas chart), js/widgets.js (sparkline, treemap, line charts),
                   js/views/ (Overview, Calendar, Option Chain, Strike OI, Futures, Strength,
                   Screens, Stock, Order Book)
tools/             set_upstox_token.py, set_kite_keys.py (hidden-input helpers that write .env)
start.command      double-click launcher for macOS (sets up .venv on first run)
start.bat          double-click launcher for Windows
Dockerfile         the website (SITE_MODE=public) for any container host
render.yaml        Render settings for the website (free plan, Singapore)
tests/             engine rules, bar building, Upstox and Kite feeds against fake clients, API, website logins
```

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

Kite mode needs one more package: `.venv/bin/pip install -r requirements-kite.txt`.

## Not built yet

- Trading journal, saved settings per person, payments.
- Holidays come from `app/data/holidays.json` (2026 so far); add each year when NSE publishes
  it. Muhurat and other special sessions are not handled.
- Coming next: a strategy payoff lab, an IV scan, and lessons with a candle-reading drill.
- Kite mode has no option chains (the F&O pages say so); use Upstox or the demo.
- Prices are rounded to a 0.05 tick. NSE's price-band tick sizes are not modelled.
- Sector labels come from a fixed map. New F&O entrants show as "Others" until added.

ZoneScope is an analytics tool. Nothing it shows is investment advice. Trading in F&O
carries a high risk of loss.

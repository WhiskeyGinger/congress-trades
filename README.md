# Congress Trades

Posts to Discord when a member of the U.S. House discloses a stock trade (STOCK Act Periodic Transaction Report).

- Source: the House Clerk's official disclosure index and filings (free, updated daily).
- Shows who traded, buy or sell, ticker, amount range, trade date, and how many days later it was disclosed.
- By default, posts a filing when at least one trade is $15,001 or more (set the `MIN_AMOUNT` variable to change it).
- Scanned paper filings can't be read automatically and are skipped.
- Senate trades are not included yet.

## Picture cards
Each filing alert carries an Odds & Ends picture card (`cardkit.py`, the same file is used in every scanner repo). It is
tinted by party (blue D, red R, purple I) and shows the member, the biggest amount, up to three trades (bought green, sold
red, with who traded and when) and how many days the disclosure took. Headless Chrome (preinstalled on GitHub's runners)
draws it. If drawing or the upload fails, the normal text alert goes out. Set the variable `DISCORD_PICK_IMAGES` to `off`
for text only.

## Track record
Every stock **buy** (sells and options are not tracked) alert is paper-tracked in `track.py`, which is kept identical in insider-buys and congress-trades:
- The entry is the closing price on the day the alert was posted, which is what a member could have bought at.
- Results are taken after **1 week, 30 days and 90 days** and compared with the S&P 500 (SPY) over the same days.
- Prices come from Yahoo's free chart API, with Stooq as a fallback. They are checked once a day after the 3 PM Central close.
- One **📊 track record** message in the channel edits itself after each daily update (pin it). Optional secret
  `SCOREBOARD_WEBHOOK_URL` sends it to another channel.
- The record is never pruned. It lives in the workflow cache (`.state/track.json`) and is copied to the `data` branch
  (`track.json`), which restores it if the cache is lost.

**Research only — not investment advice.**

## Setup
- Secret `DISCORD_WEBHOOK_URL` — the #congress-trades webhook

Actions → Congress trades → Run workflow: `probe` (check the source), `sample` (test message), `run`.

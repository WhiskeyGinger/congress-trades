# Congress Trades

Posts to Discord when a member of the U.S. House discloses a stock trade (STOCK Act Periodic Transaction Report).

- Source: the House Clerk's official disclosure index and filings (free, updated daily).
- Shows who traded, buy or sell, ticker, amount range, trade date, and how many days later it was disclosed.
- By default, posts a filing when at least one trade is $15,001 or more (set the `MIN_AMOUNT` variable to change it).
- Scanned paper filings can't be read automatically and are skipped.
- Senate trades are not included yet.

**Research only — not investment advice.**

## Setup
- Secret `DISCORD_WEBHOOK_URL` — the #congress-trades webhook

Actions → Congress trades → Run workflow: `probe` (check the source), `sample` (test message), `run`.

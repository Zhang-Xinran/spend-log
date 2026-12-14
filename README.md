# Spend Log

A personal spending tracker for iPhone. It connects to US bank accounts through
[Plaid](https://plaid.com), pulls new transactions every morning, and shows what
you spent each day and on what.

- **Spending**: one day's total, split by category, with every purchase. Swipe back day by day.
- **History**: the last 30 days as a chart, with each day's total.
- **Categories**: where the money went this week, this month or last month.
- **Banks**: connect or disconnect banks and sync on demand.
- **+** adds cash spending your banks can't see. Tap any purchase to change its category or add a note.

Income, transfers between your accounts and credit card payments are not counted
as spending, so a card bill paid from checking isn't counted twice.

## How it works

`server/` is a small Python (FastAPI) server that keeps everything in a SQLite
file in `data/` on your computer. `web/` is the phone app, a web app you add to
your iPhone home screen, where it opens full screen like a normal app.

## Run it

```sh
./run.sh
```

Then open the "On your iPhone" address in Safari on a phone on the same Wi-Fi, tap
**Share**, then **Add to Home Screen**. The Mac must be on for the phone to load data.

With no Plaid keys, the app runs in **demo mode** with sample spending.

## Connect your banks

1. Sign up at [dashboard.plaid.com](https://dashboard.plaid.com) and copy your
   client ID and secret from **Developers > Keys** into `.env`.
2. Start with `PLAID_ENV=sandbox`, restart, and connect a test bank from the
   **Banks** tab (username `user_good`, password `pass_good`).
3. When it works, request production access in the Plaid dashboard, switch to
   `PLAID_ENV=production` with your production secret, and connect your real banks.
4. Set `APP_PASSCODE` in `.env` before connecting real banks.

Some banks (such as Chase) use OAuth and need an HTTPS address registered with
Plaid as a redirect URI; that is not set up yet.

Your bank access tokens are stored only in `data/spend-log.db` on your computer.
`.env` and `data/` are never committed.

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
4. Set `APP_PASSWORD` in `.env` before connecting real banks.

Chase, Bank of America and other banks that sign you in on their own site
(OAuth) need an HTTPS address: set `PLAID_REDIRECT_URI` and add the same address
in the Plaid dashboard under **Developers > API > Allowed redirect URIs**. Connect
these banks from Safari rather than the home-screen app, so the bank's sign-in
returns to the same browser.

## Run it in the cloud (Fly.io)

So the daily sync runs and the phone works without your computer on:

```sh
fly apps create <name>
fly volumes create spend_log_data --region sjc --size 1 --app <name>
fly secrets set --app <name> PLAID_CLIENT_ID=... PLAID_SECRET=... PLAID_ENV=sandbox \
  APP_PASSWORD=... SESSION_SECRET=... PLAID_REDIRECT_URI=https://<name>.fly.dev/
fly deploy --app <name>
```

The server refuses to start on Fly without `APP_PASSWORD`. Sign-in lasts 90 days
per device; 5 wrong passwords from one address (or 20 overall) in a short time
pause sign-in attempts. Data is stored on the `spend_log_data` volume.

New transactions arrive as soon as Plaid has them: `PLAID_WEBHOOK_URL` in
`fly.toml` tells Plaid to call `/api/plaid/webhook`, which checks Plaid's
signature on every call and then syncs that bank. Banks are switched to the
current address automatically when the server starts. The nightly sync at
`SYNC_HOUR` still runs as a backup.

Your bank access tokens are stored only in the app's database: `data/spend-log.db`\non your computer, or the Fly volume in the cloud.
`.env` and `data/` are never committed.

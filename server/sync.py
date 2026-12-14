"""Pull new transactions from Plaid into the local database."""

import logging
import threading
from datetime import datetime

import categories
import db
import plaid_client
import webhook

log = logging.getLogger("spend-log.sync")

# The nightly sync, the Sync button and Plaid's webhooks can overlap; one at a
# time keeps each bank's cursor consistent.
_lock = threading.Lock()


def save_accounts(conn, item_id: str, accounts: list[dict]) -> None:
    for a in accounts:
        conn.execute(
            """INSERT INTO accounts (id, item_id, name, mask, type, subtype)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET name=excluded.name, mask=excluded.mask,
                   type=excluded.type, subtype=excluded.subtype""",
            (a["account_id"], item_id, a.get("official_name") or a["name"], a.get("mask"),
             a.get("type"), a.get("subtype")),
        )


def _upsert(conn, t: dict) -> None:
    # When a pending charge posts, Plaid gives the posted one a new id. Carry over
    # any category or note the user set on the pending one.
    carried = None
    if t.get("pending_transaction_id"):
        carried = conn.execute(
            "SELECT user_category, note FROM transactions WHERE id = ?",
            (t["pending_transaction_id"],),
        ).fetchone()

    conn.execute(
        """INSERT INTO transactions
               (id, account_id, date, name, merchant, amount, category, pending,
                user_category, note)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET
               account_id=excluded.account_id, date=excluded.date, name=excluded.name,
               merchant=excluded.merchant, amount=excluded.amount,
               category=excluded.category, pending=excluded.pending""",
        (
            t["transaction_id"],
            t["account_id"],
            t.get("authorized_date") or t["date"],
            t["name"],
            t.get("merchant_name"),
            t["amount"],
            categories.from_plaid(t.get("personal_finance_category")),
            int(bool(t.get("pending"))),
            carried["user_category"] if carried else None,
            carried["note"] if carried else None,
        ),
    )


def sync_item(conn, item) -> int:
    result = plaid_client.sync_transactions(item["access_token"], item["cursor"])
    # Accounts can be added to a bank login later; keep the list current.
    save_accounts(conn, item["id"], plaid_client.get_accounts(item["access_token"]))
    for t in result["added"] + result["modified"]:
        _upsert(conn, t)
    for r in result["removed"]:
        conn.execute("DELETE FROM transactions WHERE id = ? AND manual = 0", (r["transaction_id"],))
    conn.execute(
        "UPDATE items SET cursor = ?, last_synced = ? WHERE id = ?",
        (result["cursor"], datetime.now().isoformat(timespec="seconds"), item["id"]),
    )
    return len(result["added"])


def sync_all(item_id: str | None = None) -> dict:
    """Sync every connected bank, or just one. One bank failing does not stop the others."""
    if not plaid_client.configured():
        return {"synced": 0, "new": 0, "errors": []}
    with _lock:
        return _sync(item_id)


def _sync(item_id: str | None) -> dict:
    new, errors = 0, []
    with db.connect() as conn:
        # The demo bank has no access token and nothing to sync.
        items = conn.execute(
            "SELECT * FROM items WHERE access_token != '' AND (? IS NULL OR id = ?)", (item_id, item_id)
        ).fetchall()
        for item in items:
            try:
                new += sync_item(conn, item)
                conn.commit()
            except plaid_client.PlaidError as e:
                conn.rollback()
                log.warning("Sync failed for %s: %s", item["institution"], e)
                errors.append({"institution": item["institution"], "code": e.code, "message": str(e)})
    return {"synced": len(items), "new": new, "errors": errors}


def register_webhooks() -> None:
    """Give banks connected before webhooks existed (or under an old address) the current one."""
    url = webhook.url()
    if not url or not plaid_client.configured():
        return
    with db.connect() as conn:
        items = conn.execute(
            "SELECT id, institution, access_token FROM items WHERE access_token != '' AND webhook IS NOT ?", (url,)
        ).fetchall()
        for item in items:
            try:
                plaid_client.update_webhook(item["access_token"], url)
                conn.execute("UPDATE items SET webhook = ? WHERE id = ?", (url, item["id"]))
                conn.commit()
                log.info("Webhook registered for %s", item["institution"])
            except plaid_client.PlaidError as e:
                log.warning("Couldn't register webhook for %s: %s", item["institution"], e)

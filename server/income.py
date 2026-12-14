"""Money coming in: income, and transfers from outside your connected accounts.

Plaid's convention is amount > 0 for money out and < 0 for money in.

- Income is anything whose category (or the user's override) is "Income".
- A transfer in is "between your own accounts" when the same amount left one of
  your other connected accounts (as a transfer or card payment) within MATCH_DAYS. Those are ignored. Any other
  transfer in (Zelle from a friend, a deposit from an account that isn't
  connected) is listed as "other money in": shown, but not counted until the
  user sets its category to Income.
- Refunds (money in under a spending category) already reduce spending and are
  not income. Neither are credit card payments.
"""

import re
from datetime import date, timedelta

MATCH_DAYS = 4
EFFECTIVE = "COALESCE(t.user_category, t.category)"


def source_name(row) -> str:
    """A stable name to group one payer's deposits: drop ids, dates and refs."""
    raw = row["merchant"] or row["name"]
    name = re.sub(r"[#*]|\b(?=\w*\d)\w+\b", " ", raw)  # words containing digits
    # ACH boilerplate banks add to deposit descriptions, e.g. "PAYROLL PPD ID: 123".
    name = re.sub(r"\b(PPD|CCD|WEB|TEL|ID|DES|INDN|CO ID)\b:?", " ", name, flags=re.I)
    name = re.sub(r"\s+", " ", name).strip(" -:.")
    return name or raw.strip()


# Words that start many unrelated deposit descriptions, so they can't identify a payer.
_GENERIC = {"ach", "the", "direct", "deposit", "dep", "online", "mobile", "real", "electronic",
            "payment", "transfer", "credit", "from", "incoming", "wire", "zelle", "venmo", "orig"}


def source_key(name: str) -> str:
    """Group one payer's deposits even when banks word them differently, e.g.
    "TIKTOK INC", "TIKTOK INC PAYROLL" and "TikTok": the first distinctive word."""
    for word in re.findall(r"[a-z]+", name.lower()):
        if word not in _GENERIC and len(word) > 1:
            return word
    return name.lower()


def own_transfer_ids(conn, start: str, end: str) -> set[str]:
    """Ids of transfers in, in [start, end], that match a transfer out of another
    connected account for the same amount within MATCH_DAYS."""
    s = (date.fromisoformat(start) - timedelta(days=MATCH_DAYS)).isoformat()
    e = (date.fromisoformat(end) + timedelta(days=MATCH_DAYS)).isoformat()
    # The money-out side may be labeled a transfer or, when one of your accounts
    # pays one of your cards, a card payment.
    rows = conn.execute(
        f"""SELECT t.id, t.account_id, t.date, t.amount, {EFFECTIVE} AS cat FROM transactions t
            WHERE {EFFECTIVE} IN ('Transfer', 'Card Payment') AND t.account_id IS NOT NULL
              AND t.date BETWEEN ? AND ? ORDER BY t.date""",
        (s, e),
    ).fetchall()
    outs = [r for r in rows if r["amount"] > 0]
    rows = [r for r in rows if r["cat"] == "Transfer"]
    used: set[str] = set()
    matched: set[str] = set()
    for r in rows:
        if r["amount"] >= 0 or not (start <= r["date"] <= end):
            continue
        d = date.fromisoformat(r["date"])
        for o in outs:
            if (o["id"] not in used and o["account_id"] != r["account_id"]
                    and abs(o["amount"] + r["amount"]) < 0.005
                    and abs((date.fromisoformat(o["date"]) - d).days) <= MATCH_DAYS):
                used.add(o["id"])
                matched.add(r["id"])
                break
    return matched


def income_rows(conn, start: str, end: str):
    return conn.execute(
        f"""SELECT t.*, a.name AS account_name FROM transactions t
            LEFT JOIN accounts a ON a.id = t.account_id
            WHERE t.date BETWEEN ? AND ? AND {EFFECTIVE} = 'Income' AND t.amount < 0
            ORDER BY t.date DESC, t.rowid DESC""",
        (start, end),
    ).fetchall()


def other_in_rows(conn, start: str, end: str):
    own = own_transfer_ids(conn, start, end)
    rows = conn.execute(
        f"""SELECT t.*, a.name AS account_name FROM transactions t
            LEFT JOIN accounts a ON a.id = t.account_id
            WHERE t.date BETWEEN ? AND ? AND {EFFECTIVE} = 'Transfer' AND t.amount < 0
            ORDER BY t.date DESC, t.rowid DESC""",
        (start, end),
    ).fetchall()
    return [r for r in rows if r["id"] not in own]


def income_total(conn, start: str, end: str) -> float:
    v = conn.execute(
        f"""SELECT -SUM(t.amount) FROM transactions t
            WHERE t.date BETWEEN ? AND ? AND {EFFECTIVE} = 'Income' AND t.amount < 0""",
        (start, end),
    ).fetchone()[0]
    return round(v or 0.0, 2)

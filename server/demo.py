"""Sample spending so the app can be tried before any bank is connected."""

import random
from datetime import date, timedelta

import db

DEMO_ITEM = "demo-item"

# (merchant, category, typical amount, chance per day)
MERCHANTS = [
    ("Starbucks", "Food & Drink", 6.5, 0.45),
    ("Chipotle", "Food & Drink", 13.8, 0.25),
    ("Sweetgreen", "Food & Drink", 15.5, 0.15),
    ("DoorDash", "Food & Drink", 28.0, 0.12),
    ("Trader Joe's", "Groceries", 46.0, 0.14),
    ("Whole Foods Market", "Groceries", 72.0, 0.08),
    ("Amazon", "Shopping", 34.0, 0.18),
    ("Target", "Shopping", 41.0, 0.07),
    ("Uber", "Transport", 18.0, 0.15),
    ("MTA Subway", "Transport", 2.9, 0.4),
    ("Shell", "Transport", 44.0, 0.04),
    ("AMC Theatres", "Entertainment", 17.0, 0.04),
    ("CVS Pharmacy", "Health", 16.0, 0.05),
    ("Great Clips", "Personal Care", 24.0, 0.02),
]

# (day of month, merchant, category, amount)
MONTHLY = [
    (1, "Rent - Parkview Apartments", "Bills & Rent", 1850.00),
    (5, "Spotify", "Entertainment", 11.99),
    (8, "Verizon Wireless", "Bills & Rent", 65.00),
    (12, "Con Edison", "Bills & Rent", 78.40),
    (15, "Netflix", "Entertainment", 15.49),
    (20, "Planet Fitness", "Health", 24.99),
]


def seed(days: int = 75) -> None:
    rng = random.Random(42)
    today = date.today()
    with db.connect() as conn:
        if conn.execute("SELECT 1 FROM items WHERE id = ?", (DEMO_ITEM,)).fetchone():
            return
        conn.execute(
            "INSERT INTO items (id, access_token, institution) VALUES (?, '', 'Demo Bank')",
            (DEMO_ITEM,),
        )
        conn.executemany(
            "INSERT INTO accounts (id, item_id, name, mask, type, subtype) VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("demo-checking", DEMO_ITEM, "Everyday Checking", "0000", "depository", "checking"),
                ("demo-credit", DEMO_ITEM, "Rewards Credit Card", "1111", "credit", "credit card"),
            ],
        )

        rows = []
        for back in range(days):
            d = today - timedelta(days=back)
            ds = d.isoformat()
            n = 0

            def add(name, category, amount, account="demo-credit"):
                nonlocal n
                n += 1
                rows.append((f"demo-{ds}-{n}", account, ds, name, name, round(amount, 2),
                             category, int(back == 0 and n == 1)))

            for name, category, typical, chance in MERCHANTS:
                if rng.random() < chance:
                    add(name, category, typical * rng.uniform(0.7, 1.35))
            for day, name, category, amount in MONTHLY:
                if d.day == day:
                    add(name, category, amount, "demo-checking")
            if d.day in (1, 15):
                add("Acme Corp Payroll", "Income", -2450.00, "demo-checking")
            if d.day == 22:
                add("Rewards Card Payment", "Card Payment", 1200.00, "demo-checking")

        conn.executemany(
            """INSERT INTO transactions (id, account_id, date, name, merchant, amount, category, pending)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            rows,
        )


def clear() -> None:
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM transactions WHERE account_id IN (SELECT id FROM accounts WHERE item_id = ?)",
            (DEMO_ITEM,),
        )
        conn.execute("DELETE FROM items WHERE id = ?", (DEMO_ITEM,))

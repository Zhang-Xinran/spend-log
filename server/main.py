"""Spend Log server: syncs bank transactions daily and serves the phone app."""

import asyncio
import json
import logging
import os
import threading
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

from fastapi import FastAPI, HTTPException, Request, Response  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

import auth  # noqa: E402
import categories  # noqa: E402
import income  # noqa: E402
import db  # noqa: E402
import demo  # noqa: E402
import plaid_client  # noqa: E402
import sync  # noqa: E402
import webhook  # noqa: E402
import wishlist  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("spend-log")

SYNC_HOUR = int(os.getenv("SYNC_HOUR", "6"))  # local hour for the daily sync


async def daily_sync_loop():
    while True:
        now = datetime.now()
        next_run = now.replace(hour=SYNC_HOUR, minute=0, second=0, microsecond=0)
        if next_run <= now:
            next_run += timedelta(days=1)
        await asyncio.sleep((next_run - now).total_seconds())
        result = await asyncio.to_thread(sync.sync_all)
        log.info("Daily sync: %s", result)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.getenv("FLY_APP_NAME") and not auth.enabled():
        raise RuntimeError("APP_PASSWORD must be set on a public server: fly secrets set APP_PASSWORD=...")
    db.init()
    if plaid_client.configured():
        log.info("Plaid %s mode", plaid_client.env())
        await asyncio.to_thread(sync.register_webhooks)
        await asyncio.to_thread(sync.sync_all)
    else:
        log.info("No Plaid keys in .env: running in demo mode with sample data")
        demo.seed()
    task = asyncio.create_task(daily_sync_loop())
    yield
    task.cancel()


# No interactive API docs: on a public server they would only help an attacker.
app = FastAPI(title="Spend Log", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


# The Plaid webhook checks Plaid's own signature instead of a sign-in.
OPEN_PATHS = {"/api/status", "/api/login", "/api/logout", "/api/plaid/webhook"}


def client_ip(request: Request) -> str:
    # Fly's proxy sets Fly-Client-IP to the real client address.
    return request.headers.get("fly-client-ip") or (request.client.host if request.client else "?")


@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    if (auth.enabled() and path.startswith("/api/") and path not in OPEN_PATHS
            and not auth.valid_session(request.cookies.get(auth.COOKIE))):
        return JSONResponse({"detail": "Please sign in"}, status_code=401)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


# ---------- helpers ----------

SPENDING_SQL = "COALESCE(t.user_category, t.category) IN ({})".format(
    ",".join("?" * len(categories.SPENDING))
)


def parse_range(start: str | None, end: str | None) -> tuple[str, str]:
    try:
        e = date.fromisoformat(end) if end else date.today()
        s = date.fromisoformat(start) if start else e
    except ValueError:
        raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if s > e:
        raise HTTPException(400, "start is after end")
    return s.isoformat(), e.isoformat()


def tx_row(r) -> dict:
    return {
        "id": r["id"],
        "date": r["date"],
        "name": r["merchant"] or r["name"],
        "description": r["name"],
        "amount": r["amount"],
        "category": r["user_category"] or r["category"],
        "note": r["note"],
        "pending": bool(r["pending"]),
        "manual": bool(r["manual"]),
        "account": r["account_name"] or "Cash",
        "is_spending": (r["user_category"] or r["category"]) in categories.SPENDING,
    }


# ---------- API ----------

@app.get("/api/status")
def status():
    with db.connect() as conn:
        last = conn.execute("SELECT MAX(last_synced) FROM items").fetchone()[0]
    return {
        "mode": plaid_client.env() if plaid_client.configured() else "demo",
        "last_synced": last,
        "login_required": auth.enabled(),
        "categories": categories.SPENDING,
        "all_categories": categories.ALL,
    }


class Login(BaseModel):
    password: str = Field(max_length=200)


@app.post("/api/login")
def login(body: Login, request: Request, response: Response):
    if not auth.enabled():
        return {"ok": True}
    client = client_ip(request)
    wait = auth.retry_after(client)
    if wait:
        raise HTTPException(429, f"Too many wrong passwords. Try again in {(wait + 59) // 60} min.",
                            headers={"Retry-After": str(wait)})
    if not auth.check_password(client, body.password):
        log.warning("Wrong password from %s", client)
        raise HTTPException(401, "Wrong password")
    value, max_age = auth.new_session()
    response.set_cookie(auth.COOKIE, value, max_age=max_age, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https")
    return {"ok": True}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


def spending_total(conn, start: str, end: str) -> float:
    """Spending in [start, end], with refunds offsetting only their own category."""
    rows = conn.execute(
        f"""SELECT SUM(t.amount) FROM transactions t
            WHERE t.date BETWEEN ? AND ? AND {SPENDING_SQL}
            GROUP BY COALESCE(t.user_category, t.category)""",
        (start, end, *categories.SPENDING),
    ).fetchall()
    return round(sum(max(r[0], 0.0) for r in rows), 2)


def last_months(n: int, today: date) -> list[tuple[str, str, str]]:
    """(label YYYY-MM, first day, last day) for the last n months, oldest first."""
    out = []
    y, m = today.year, today.month
    for _ in range(n):
        first = date(y, m, 1)
        nxt = date(y + (m == 12), m % 12 + 1, 1)
        out.append((first.strftime("%Y-%m"), first.isoformat(), (nxt - timedelta(days=1)).isoformat()))
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return out[::-1]


@app.get("/api/income")
def income_summary(start: str | None = None, end: str | None = None):
    s, e = parse_range(start, end)
    with db.connect() as conn:
        rows = income.income_rows(conn, s, e)
        other = income.other_in_rows(conn, s, e)
        spent = spending_total(conn, s, e)
        months = [
            {"month": label, "income": income.income_total(conn, a, b), "spent": spending_total(conn, a, b)}
            for label, a, b in last_months(12, date.today())
        ]

    # Group by payer; show each group under the shortest way its name was written.
    txs = []
    by_source: dict[str, dict] = {}
    for r in rows:
        tx = tx_row(r)
        name = income.source_name(r)
        src = by_source.setdefault(income.source_key(name), {"source": name, "total": 0.0, "count": 0})
        if len(name) < len(src["source"]):
            src["source"] = name
        src["total"] += -r["amount"]
        src["count"] += 1
        tx["source_key"] = income.source_key(name)
        txs.append(tx)
    for tx in txs:
        tx["source"] = by_source[tx.pop("source_key")]["source"]

    total = round(sum(-r["amount"] for r in rows), 2)
    return {
        "start": s,
        "end": e,
        "total": total,
        "spent": spent,
        "left_over": round(total - spent, 2),
        "by_source": sorted(
            ({**v, "total": round(v["total"], 2)} for v in by_source.values()),
            key=lambda v: -v["total"],
        ),
        "transactions": txs,
        "other_in": [tx_row(r) for r in other],
        "other_in_total": round(sum(-r["amount"] for r in other), 2),
        "by_month": months,
    }


@app.get("/api/summary")
def summary(start: str | None = None, end: str | None = None):
    s, e = parse_range(start, end)
    with db.connect() as conn:
        by_cat = conn.execute(
            f"""SELECT COALESCE(t.user_category, t.category) AS category,
                       SUM(t.amount) AS total, COUNT(*) AS count
                FROM transactions t WHERE t.date BETWEEN ? AND ? AND {SPENDING_SQL}
                GROUP BY 1 HAVING total > 0 ORDER BY total DESC""",
            (s, e, *categories.SPENDING),
        ).fetchall()
        # A refund offsets spending in its own category only, and never takes a
        # category below zero: a refunded November flight can't make December's
        # restaurants look free, or the month's total negative.
        by_day: dict[str, float] = {}
        for day, total in conn.execute(
            f"""SELECT t.date, SUM(t.amount) FROM transactions t
                WHERE t.date BETWEEN ? AND ? AND {SPENDING_SQL}
                GROUP BY t.date, COALESCE(t.user_category, t.category)""",
            (s, e, *categories.SPENDING),
        ).fetchall():
            by_day[day] = by_day.get(day, 0.0) + max(total, 0.0)

    days, d = [], date.fromisoformat(s)
    while d <= date.fromisoformat(e):
        days.append({"date": d.isoformat(), "total": round(by_day.get(d.isoformat(), 0.0), 2)})
        d += timedelta(days=1)

    return {
        "start": s,
        "end": e,
        "total": round(sum(r["total"] for r in by_cat), 2),
        "by_category": [
            {"category": r["category"], "total": round(r["total"], 2), "count": r["count"]}
            for r in by_cat
        ],
        "by_day": days,
    }


@app.get("/api/transactions")
def list_transactions(start: str | None = None, end: str | None = None, category: str | None = None):
    s, e = parse_range(start, end)
    sql = """SELECT t.*, a.name AS account_name FROM transactions t
             LEFT JOIN accounts a ON a.id = t.account_id
             WHERE t.date BETWEEN ? AND ?"""
    args: list = [s, e]
    if category:
        sql += " AND COALESCE(t.user_category, t.category) = ?"
        args.append(category)
    sql += " ORDER BY t.date DESC, t.rowid DESC"
    with db.connect() as conn:
        return [tx_row(r) for r in conn.execute(sql, args).fetchall()]


class NewTransaction(BaseModel):
    date: str
    name: str = Field(min_length=1, max_length=100)
    amount: float = Field(gt=0)
    category: str
    note: str | None = None


@app.post("/api/transactions")
def add_transaction(body: NewTransaction):
    parse_range(body.date, body.date)
    if body.category not in categories.ALL:
        raise HTTPException(400, "Unknown category")
    tx_id = f"manual-{uuid.uuid4()}"
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO transactions (id, account_id, date, name, merchant, amount, category, note, manual)
               VALUES (?, NULL, ?, ?, ?, ?, ?, ?, 1)""",
            (tx_id, body.date, body.name, body.name, round(body.amount, 2), body.category, body.note),
        )
    return {"id": tx_id}


class TransactionUpdate(BaseModel):
    category: str | None = None
    note: str | None = None


@app.patch("/api/transactions/{tx_id}")
def update_transaction(tx_id: str, body: TransactionUpdate):
    if body.category is not None and body.category not in categories.ALL:
        raise HTTPException(400, "Unknown category")
    with db.connect() as conn:
        if not conn.execute("SELECT 1 FROM transactions WHERE id = ?", (tx_id,)).fetchone():
            raise HTTPException(404, "Transaction not found")
        if body.category is not None:
            conn.execute("UPDATE transactions SET user_category = ? WHERE id = ?", (body.category, tx_id))
        if body.note is not None:
            conn.execute("UPDATE transactions SET note = ? WHERE id = ?", (body.note or None, tx_id))
    return {"ok": True}


@app.delete("/api/transactions/{tx_id}")
def delete_transaction(tx_id: str):
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM transactions WHERE id = ? AND manual = 1", (tx_id,))
    if cur.rowcount == 0:
        raise HTTPException(404, "Only entries you added by hand can be deleted")
    return {"ok": True}


# ---------- wishlist ----------

def wish_row(r) -> dict:
    return {k: r[k] for k in ("id", "url", "name", "price", "image", "note", "added", "bought")}


@app.get("/api/wishlist")
def list_wishes():
    today = date.today()
    first = today.replace(day=1).isoformat()
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM wishlist ORDER BY bought IS NOT NULL, COALESCE(bought, added) DESC, id DESC"
        ).fetchall()
        earned = income.income_total(conn, first, today.isoformat())
        spent = spending_total(conn, first, today.isoformat())
    items = [wish_row(r) for r in rows]
    return {
        "items": items,
        "total": round(sum(i["price"] or 0 for i in items if not i["bought"]), 2),
        "left_over": round(earned - spent, 2),
    }


class WishPreview(BaseModel):
    url: str = Field(max_length=2000)


@app.post("/api/wishlist/preview")
def wish_preview(body: WishPreview):
    try:
        return wishlist.preview(body.url)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except wishlist.PreviewError as e:
        raise HTTPException(422, str(e))


class Wish(BaseModel):
    url: str | None = Field(None, max_length=2000)
    name: str = Field(min_length=1, max_length=200)
    price: float | None = Field(None, ge=0, lt=1_000_000)
    image: str | None = Field(None, max_length=2000)
    note: str | None = Field(None, max_length=500)


def _wish_values(body: Wish) -> tuple:
    try:
        url = wishlist.clean_url(body.url) if body.url and body.url.strip() else None
        image = wishlist.clean_url(body.image) if body.image else None
    except ValueError as e:
        raise HTTPException(400, str(e))
    price = round(body.price, 2) if body.price is not None else None
    return url, body.name.strip(), price, image, (body.note or "").strip() or None


@app.post("/api/wishlist")
def add_wish(body: Wish):
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO wishlist (url, name, price, image, note, added) VALUES (?, ?, ?, ?, ?, ?)",
            (*_wish_values(body), date.today().isoformat()),
        )
    return {"id": cur.lastrowid}


@app.put("/api/wishlist/{wish_id}")
def edit_wish(wish_id: int, body: Wish):
    with db.connect() as conn:
        cur = conn.execute(
            "UPDATE wishlist SET url = ?, name = ?, price = ?, image = ?, note = ? WHERE id = ?",
            (*_wish_values(body), wish_id),
        )
    if cur.rowcount == 0:
        raise HTTPException(404, "Not on your wishlist")
    return {"ok": True}


class WishBought(BaseModel):
    bought: bool


@app.post("/api/wishlist/{wish_id}/bought")
def mark_bought(wish_id: int, body: WishBought):
    with db.connect() as conn:
        cur = conn.execute("UPDATE wishlist SET bought = ? WHERE id = ?",
                           (date.today().isoformat() if body.bought else None, wish_id))
    if cur.rowcount == 0:
        raise HTTPException(404, "Not on your wishlist")
    return {"ok": True}


@app.delete("/api/wishlist/{wish_id}")
def delete_wish(wish_id: int):
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM wishlist WHERE id = ?", (wish_id,))
    if cur.rowcount == 0:
        raise HTTPException(404, "Not on your wishlist")
    return {"ok": True}


@app.get("/api/accounts")
def list_accounts():
    with db.connect() as conn:
        items = conn.execute("SELECT id, institution, last_synced FROM items").fetchall()
        return [
            {
                "id": i["id"],
                "institution": i["institution"],
                "last_synced": i["last_synced"],
                "demo": i["id"] == demo.DEMO_ITEM,
                "accounts": [
                    dict(a) for a in conn.execute(
                        "SELECT name, mask, type, subtype FROM accounts WHERE item_id = ? ORDER BY name",
                        (i["id"],),
                    ).fetchall()
                ],
            }
            for i in items
        ]


def _need_plaid():
    if not plaid_client.configured():
        raise HTTPException(400, "Add your Plaid keys to .env to connect a bank")


@app.post("/api/link/token")
def link_token():
    _need_plaid()
    try:
        return {"link_token": plaid_client.create_link_token("spend-log-owner")}
    except plaid_client.PlaidError as e:
        raise HTTPException(502, str(e))


class LinkSuccess(BaseModel):
    public_token: str
    institution: str | None = None


@app.post("/api/link/exchange")
def link_exchange(body: LinkSuccess):
    _need_plaid()
    try:
        access_token, item_id = plaid_client.exchange_public_token(body.public_token)
        accounts = plaid_client.get_accounts(access_token)
    except plaid_client.PlaidError as e:
        raise HTTPException(502, str(e))
    with db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO items (id, access_token, institution, webhook) VALUES (?, ?, ?, ?)",
            (item_id, access_token, body.institution or "Bank", webhook.url()),
        )
        sync.save_accounts(conn, item_id, accounts)
    demo.clear()  # real data replaces the sample data
    # Plaid is still preparing a new bank's history (and its categories) for a
    # few minutes after linking, so sync again shortly instead of waiting a day.
    for delay in (60, 300):
        threading.Timer(delay, sync.sync_all).start()
    return sync.sync_all()


@app.post("/api/plaid/webhook")
async def plaid_webhook(request: Request):
    if int(request.headers.get("content-length") or 0) > 65536:
        raise HTTPException(413, "Too large")
    body = await request.body()
    ok = await asyncio.to_thread(webhook.verify, request.headers.get("plaid-verification"), body)
    if not ok:
        log.warning("Ignored a webhook that wasn't signed by Plaid")
        raise HTTPException(401, "Not verified")
    try:
        msg = json.loads(body)
    except ValueError:
        raise HTTPException(400, "Bad JSON")
    kind, code, item_id = msg.get("webhook_type"), msg.get("webhook_code"), msg.get("item_id")
    log.info("Plaid webhook %s %s", kind, code)
    if kind == "TRANSACTIONS" and code in ("SYNC_UPDATES_AVAILABLE", "DEFAULT_UPDATE", "INITIAL_UPDATE",
                                           "HISTORICAL_UPDATE", "TRANSACTIONS_REMOVED"):
        # Answer Plaid right away; sync in the background.
        threading.Thread(target=lambda: log.info("Webhook sync: %s", sync.sync_all(item_id)), daemon=True).start()
    elif kind == "ITEM" and msg.get("error"):
        log.warning("Plaid says a bank needs attention: %s", msg["error"].get("error_code"))
    return {"ok": True}


@app.post("/api/sync")
def sync_now():
    return sync.sync_all()


@app.delete("/api/items/{item_id}")
def remove_bank(item_id: str):
    with db.connect() as conn:
        item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if not item:
        raise HTTPException(404, "Bank not found")
    if item_id == demo.DEMO_ITEM:
        demo.clear()
        return {"ok": True}
    try:
        plaid_client.remove_item(item["access_token"])
    except plaid_client.PlaidError as e:
        log.warning("Plaid could not remove %s: %s", item["institution"], e)
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM transactions WHERE account_id IN (SELECT id FROM accounts WHERE item_id = ?)",
            (item_id,),
        )
        conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
    return {"ok": True}


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")

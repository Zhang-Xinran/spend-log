"""Minimal client for Plaid's REST API (https://plaid.com/docs/api/).

Plaid's HTTP API is stable and small for what this app needs, so it is called
directly rather than through the generated SDK.
"""

import json
import os
import ssl
import urllib.error
import urllib.request

import certifi

HOSTS = {
    "sandbox": "https://sandbox.plaid.com",
    "production": "https://production.plaid.com",
}


# python.org's macOS Python ships without root certificates, so use certifi's.
_SSL = ssl.create_default_context(cafile=certifi.where())


class PlaidError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


def env() -> str:
    return os.getenv("PLAID_ENV", "sandbox").lower()


def configured() -> bool:
    return bool(os.getenv("PLAID_CLIENT_ID") and os.getenv("PLAID_SECRET"))


def _post(path: str, body: dict) -> dict:
    host = HOSTS.get(env())
    if host is None:
        raise PlaidError("BAD_CONFIG", f"PLAID_ENV must be one of {', '.join(HOSTS)}")
    payload = {
        "client_id": os.environ["PLAID_CLIENT_ID"],
        "secret": os.environ["PLAID_SECRET"],
        **body,
    }
    req = urllib.request.Request(
        host + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30, context=_SSL) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        try:
            err = json.load(e)
            raise PlaidError(err.get("error_code", str(e.code)), err.get("error_message", "")) from None
        except (ValueError, AttributeError):
            raise PlaidError(str(e.code), e.reason) from None


def create_link_token(user_id: str) -> str:
    resp = _post("/link/token/create", {
        "client_name": "Spend Log",
        "language": "en",
        "country_codes": ["US"],
        "user": {"client_user_id": user_id},
        "products": ["transactions"],
        "transactions": {"days_requested": 365},
        # Banks like Chase and Bank of America sign you in on their own site, then
        # send you back here. Plaid only allows HTTPS addresses registered in its
        # dashboard (Developers > API > Allowed redirect URIs).
        **({"redirect_uri": os.environ["PLAID_REDIRECT_URI"]} if os.getenv("PLAID_REDIRECT_URI") else {}),
        # Plaid calls this address when a bank has new transactions.
        **({"webhook": os.environ["PLAID_WEBHOOK_URL"]} if os.getenv("PLAID_WEBHOOK_URL") else {}),
    })
    return resp["link_token"]


def exchange_public_token(public_token: str) -> tuple[str, str]:
    resp = _post("/item/public_token/exchange", {"public_token": public_token})
    return resp["access_token"], resp["item_id"]


def get_accounts(access_token: str) -> list[dict]:
    return _post("/accounts/get", {"access_token": access_token})["accounts"]


def sync_transactions(access_token: str, cursor: str | None) -> dict:
    """Fetch every change since `cursor`.

    Returns {"added", "modified", "removed", "cursor"}. If the data changes while
    paging, Plaid asks for the whole run to restart from the original cursor.
    """
    for _ in range(3):
        added, modified, removed = [], [], []
        next_cursor = cursor
        try:
            while True:
                body = {"access_token": access_token, "count": 500}
                if next_cursor:
                    body["cursor"] = next_cursor
                page = _post("/transactions/sync", body)
                added += page["added"]
                modified += page["modified"]
                removed += page["removed"]
                next_cursor = page["next_cursor"]
                if not page["has_more"]:
                    return {"added": added, "modified": modified, "removed": removed, "cursor": next_cursor}
        except PlaidError as e:
            if e.code != "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION":
                raise
    raise PlaidError("SYNC_FAILED", "Transactions kept changing during sync; try again later")


def update_webhook(access_token: str, url: str) -> None:
    _post("/item/webhook/update", {"access_token": access_token, "webhook": url})


def webhook_verification_key(key_id: str) -> dict:
    return _post("/webhook_verification_key/get", {"key_id": key_id})["key"]


def remove_item(access_token: str) -> None:
    _post("/item/remove", {"access_token": access_token})

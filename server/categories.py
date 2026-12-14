"""Friendly spending categories, mapped from Plaid's personal finance categories."""

# Categories a user can pick, in display order.
SPENDING = [
    "Food & Drink",
    "Groceries",
    "Shopping",
    "Transport",
    "Travel",
    "Bills & Rent",
    "Health",
    "Personal Care",
    "Entertainment",
    "Home",
    "Services",
    "Fees",
    "Gifts & Donations",
    "Other",
]

# Money movements that are not spending. Excluded from totals, so a credit card
# payment from checking is not counted a second time.
NOT_SPENDING = ["Income", "Transfer", "Card Payment"]

ALL = SPENDING + NOT_SPENDING

_PRIMARY = {
    "INCOME": "Income",
    "TRANSFER_IN": "Transfer",
    "TRANSFER_OUT": "Transfer",
    "LOAN_PAYMENTS": "Card Payment",
    "BANK_FEES": "Fees",
    "ENTERTAINMENT": "Entertainment",
    "FOOD_AND_DRINK": "Food & Drink",
    "GENERAL_MERCHANDISE": "Shopping",
    "HOME_IMPROVEMENT": "Home",
    "MEDICAL": "Health",
    "PERSONAL_CARE": "Personal Care",
    "GENERAL_SERVICES": "Services",
    "GOVERNMENT_AND_NON_PROFIT": "Gifts & Donations",
    "TRANSPORTATION": "Transport",
    "TRAVEL": "Travel",
    "RENT_AND_UTILITIES": "Bills & Rent",
}

_DETAILED = {
    "FOOD_AND_DRINK_GROCERIES": "Groceries",
}


def from_plaid(pfc: dict | None) -> str:
    if not pfc:
        return "Other"
    return _DETAILED.get(pfc.get("detailed") or "") or _PRIMARY.get(pfc.get("primary") or "", "Other")

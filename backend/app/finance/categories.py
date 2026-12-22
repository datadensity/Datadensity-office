"""Expense categories. A fixed list keeps reports consistent and gives document
classification (Phase 5) a closed set to choose from. Adding one is safe;
renaming or removing one would orphan existing expenses."""

EXPENSE_CATEGORIES: tuple[str, ...] = (
    "Advertising and marketing",
    "Bank and payment fees",
    "Contractors and professional services",
    "Equipment and hardware",
    "Insurance",
    "Meals and entertainment",
    "Office supplies",
    "Rent and utilities",
    "Salaries and benefits",
    "Software and subscriptions",
    "Taxes and licences",
    "Telephone and internet",
    "Training and education",
    "Travel",
    "Other",
)

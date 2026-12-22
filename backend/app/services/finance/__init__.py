"""Finance services (plan Phase 4): customers, vendors, invoices, expenses.

Each service works on one `FinanceContext` (one organisation, one request) and
depends only on the `Repository` protocol, so it runs unchanged on Google Sheets
or the in-memory store (tests), and later on PostgreSQL.
"""

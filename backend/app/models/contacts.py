"""Customers and vendors (plan §4.1, §4.2). Stored in the Customers / Vendors tabs."""

from enum import StrEnum

from app.models.base import BaseRecord


class ContactStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"  # hidden from pickers; history and references stay intact


class Contact(BaseRecord):
    status: ContactStatus = ContactStatus.ACTIVE
    name: str
    email: str | None = None
    phone: str | None = None
    tax_id: str | None = None
    currency: str | None = None  # default for new invoices / expenses
    payment_terms_days: int | None = None
    notes: str | None = None


class Customer(Contact):
    billing_address: str | None = None


class Vendor(Contact):
    address: str | None = None

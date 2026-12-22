import type { ContactKind } from "@/lib/api/finance";

export const CONTACT_KINDS: readonly ContactKind[] = ["customers", "vendors"];

export function isContactKind(value: string): value is ContactKind {
  return (CONTACT_KINDS as readonly string[]).includes(value);
}

export const CONTACT_NOUN: Record<ContactKind, { one: string; many: string }> = {
  customers: { one: "Customer", many: "Customers" },
  vendors: { one: "Vendor", many: "Vendors" },
};

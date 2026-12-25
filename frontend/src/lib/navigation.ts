/**
 * Single source of truth for the app's sections (plan §9).
 * The sidebar and each section's page header read from here.
 */

export type SectionId =
  | "overview"
  | "copilot"
  | "inbox"
  | "documents"
  | "invoices"
  | "expenses"
  | "banking"
  | "people"
  | "reimbursements"
  | "payroll"
  | "approvals"
  | "contacts"
  | "integrations"
  | "settings";

export type SectionGroup = "finance" | "hr";

/** The sidebar's collapsible groups, in order. */
export const GROUPS: readonly { id: SectionGroup; label: string }[] = [
  { id: "finance", label: "Finance" },
  { id: "hr", label: "HR" },
];

export interface Section {
  id: SectionId;
  label: string;
  href: string;
  description: string;
  /** The sidebar group it sits in; none: always shown, above or below the groups. */
  group?: SectionGroup;
  /** Only owners and admins see it (the API refuses everyone else anyway). */
  managersOnly?: boolean;
}

export const SECTIONS: readonly Section[] = [
  {
    id: "overview",
    label: "Overview",
    href: "/dashboard",
    description: "Revenue, outstanding invoices, expenses and pending approvals at a glance.",
  },
  {
    id: "copilot",
    label: "Copilot",
    href: "/copilot",
    group: "finance",
    description:
      "Ask about your books or describe a transaction. Datadensity office drafts it from your records; nothing is saved until you confirm.",
  },
  {
    id: "inbox",
    label: "Inbox",
    href: "/inbox",
    group: "finance",
    description: "Incoming emails, documents and instructions, and what Datadensity office proposes.",
  },
  {
    id: "documents",
    label: "Documents",
    href: "/documents",
    group: "finance",
    description:
      "Upload bills, receipts and invoices. Datadensity office reads them, checks them against your books and drafts the record.",
  },
  {
    id: "invoices",
    label: "Invoices",
    href: "/invoices",
    group: "finance",
    description: "Create, track and follow up on invoices sent to customers.",
  },
  {
    id: "expenses",
    label: "Expenses",
    href: "/expenses",
    group: "finance",
    description: "Bills and receipts from vendors, categorised and matched to documents.",
  },
  {
    id: "banking",
    label: "Banking",
    href: "/banking",
    group: "finance",
    description:
      "Bank and cash accounts. Payments you record land here, so every balance is always up to date.",
  },
  {
    id: "approvals",
    label: "Approvals",
    href: "/approvals",
    group: "finance",
    description: "Every proposed operation waits here until an authorised person approves it.",
  },
  {
    id: "contacts",
    label: "Contacts",
    href: "/contacts",
    group: "finance",
    description: "Customers and vendors, with their transaction history.",
  },
  {
    id: "people",
    label: "People",
    href: "/people",
    description:
      "Employees: onboarding links, personal details, documents and E-ID cards. Only owners and admins see this.",
    group: "hr",
    managersOnly: true,
  },
  {
    id: "reimbursements",
    label: "Reimbursements",
    href: "/reimbursements",
    description:
      "Expenses employees claim in the employee portal. Approve to book them as expenses, then pay them from a bank account.",
    group: "hr",
    managersOnly: true,
  },
  {
    id: "payroll",
    label: "Payroll",
    href: "/payroll",
    description:
      "Monthly salaries and TDS under the new tax regime: payslips, what was held or not, and the challan. Prepared for your CA to check.",
    group: "hr",
    managersOnly: true,
  },
  {
    id: "integrations",
    label: "Integrations",
    href: "/integrations",
    description: "Google Sheets, Drive, Gmail, Slack, WhatsApp and accounting software.",
  },
  {
    id: "settings",
    label: "Settings",
    href: "/settings",
    description: "Organisation details, team members, permissions and approval rules.",
  },
] as const;

export function getSection(id: SectionId): Section {
  const section = SECTIONS.find((s) => s.id === id);
  if (!section) throw new Error(`Unknown section: ${id}`);
  return section;
}

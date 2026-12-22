"use client";

import { useOrganization } from "@/components/session/session-provider";
import { Panel } from "@/components/ui/panel";
import type { Role } from "@/lib/api/organizations";
import { cn } from "@/lib/cn";

const ROLES: Role[] = ["OWNER", "ADMIN", "MEMBER"];
const LABEL: Record<Role, string> = { OWNER: "Owner", ADMIN: "Admin", MEMBER: "Member" };

/**
 * What each role may do. A summary of the server's rules (organization_service,
 * finance/lifecycle, approvals/policy); the server enforces them regardless.
 */
export function PermissionsPanel() {
  const org = useOrganization();
  const adminsApprove = org.approvers === "MANAGERS";
  const rows: [string, Record<Role, boolean>][] = [
    ["Create drafts, upload documents, use the copilot", all(true)],
    ["Submit records for approval", all(true)],
    ["See every Inbox message", { OWNER: true, ADMIN: true, MEMBER: false }],
    ["Approve or reject requests", { OWNER: true, ADMIN: adminsApprove, MEMBER: false }],
    ["Record payments, cancel and archive", { OWNER: true, ADMIN: true, MEMBER: false }],
    ["Edit organisation, connect channels", { OWNER: true, ADMIN: true, MEMBER: false }],
    ["Invite and remove members", { OWNER: true, ADMIN: true, MEMBER: false }],
    ["Change roles and approval rules", { OWNER: true, ADMIN: false, MEMBER: false }],
  ];

  return (
    <Panel title="Permissions">
      <table className="-my-2 w-full text-[12px]">
        <thead>
          <tr>
            <th className="py-2 text-left font-normal text-faint">
              <span className="sr-only">Action</span>
            </th>
            {ROLES.map((r) => (
              <th
                key={r}
                className={cn(
                  "w-14 py-2 text-center text-[10px] font-normal uppercase tracking-[0.14em]",
                  r === org.role ? "text-accent" : "text-muted",
                )}
              >
                {LABEL[r]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {rows.map(([action, allowed]) => (
            <tr key={action}>
              <td className="py-2 pr-3 text-muted">{action}</td>
              {ROLES.map((r) => (
                <td
                  key={r}
                  className={cn("text-center", allowed[r] ? "text-positive" : "text-faint")}
                  aria-label={allowed[r] ? "Allowed" : "Not allowed"}
                >
                  {allowed[r] ? "■" : "—"}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

function all(value: boolean): Record<Role, boolean> {
  return { OWNER: value, ADMIN: value, MEMBER: value };
}

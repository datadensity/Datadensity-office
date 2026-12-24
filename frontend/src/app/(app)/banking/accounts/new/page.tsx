import type { Metadata } from "next";
import { NewAccount } from "../../_components/new-account";

export const metadata: Metadata = { title: "Add account" };

export default function NewAccountPage() {
  return <NewAccount />;
}
